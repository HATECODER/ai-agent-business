"""Quotations: prices read from the catalog, one approval, a customer link and one order.

An agent or member proposes ``draft_quotation``; on approval every price is read again and the
quotation is refused if one changed. A discount can only come from a member with
``quotes.approve``. BizPilot never sends a quotation: the owner shares the link or the PDF.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.business_date import BUSINESS_TIMEZONE, business_date
from backend.app.database import tenant_transaction
from backend.app.leads import _audit, _one_line, add_event
from backend.app.pay_links import TOKEN_PATTERN, new_token, public_app_url, token_hash

DEFAULT_VALID_DAYS, MAX_VALID_DAYS = 14, 90
LINK_TTL = timedelta(days=14)
MAX_LINES = 20
QUOTE_KEY = r"^Q-[0-9]{4}-[0-9]{4,6}$"


class QuotationsUnavailable(RuntimeError):
    """Quotation data could not be read or written."""


class QuotationRejected(ValueError):
    """A controlled refusal that is safe to show."""


def shop_today() -> date:
    """The real date in Bangladesh: validity is a promise to a customer, even in a demo workspace."""
    return datetime.now(BUSINESS_TIMEZONE).date()


# --- Proposal payloads -------------------------------------------------------------

class QuoteLinePayload(BaseModel):
    sku: str = Field(min_length=1, max_length=120)
    product: str = Field(default="", max_length=401)
    quantity: int = Field(ge=1, le=10_000)
    unit_price_minor: int = Field(ge=0)


class DraftQuotationPayload(BaseModel):
    lead_key: str | None = Field(default=None, max_length=40)
    customer_key: str | None = Field(default=None, max_length=120)
    customer_name: str = Field(min_length=1, max_length=200)
    lines: list[QuoteLinePayload] = Field(min_length=1, max_length=MAX_LINES)
    subtotal_minor: int = Field(ge=0)
    discount_minor: int = Field(default=0, ge=0)
    total_minor: int = Field(ge=0)
    valid_until: date
    note: str = Field(default="", max_length=300)

    _note = field_validator("note", mode="before")(_one_line)

    @model_validator(mode="after")
    def _consistent(self) -> DraftQuotationPayload:
        if not (self.lead_key or self.customer_key):
            raise ValueError("a quotation needs a lead or a customer")
        skus = [line.sku.upper() for line in self.lines]
        if len(set(skus)) != len(skus):
            raise ValueError("each SKU may appear once")
        if self.subtotal_minor != sum(line.quantity * line.unit_price_minor for line in self.lines):
            raise ValueError("subtotal does not match the lines")
        if self.discount_minor > self.subtotal_minor:
            raise ValueError("the discount cannot be more than the subtotal")
        if self.total_minor != self.subtotal_minor - self.discount_minor:
            raise ValueError("total does not match")
        return self


class ConvertQuotationPayload(BaseModel):
    quote_key: str = Field(pattern=QUOTE_KEY)
    customer_name: str = Field(default="", max_length=200)  # shown on the approval card
    total_minor: int = Field(default=0, ge=0)


class QuoteRequestLine(BaseModel):
    sku: str = Field(min_length=1, max_length=120)
    quantity: int = Field(ge=1, le=10_000)


class QuoteRequest(BaseModel):
    """What someone asks for. Prices and names are never part of it."""

    lead_key: str | None = Field(default=None, max_length=40)
    customer_key: str | None = Field(default=None, max_length=120)
    lines: list[QuoteRequestLine] = Field(min_length=1, max_length=MAX_LINES)
    note: str = Field(default="", max_length=300)
    valid_days: int = Field(default=DEFAULT_VALID_DAYS, ge=1, le=MAX_VALID_DAYS)


# --- Views -------------------------------------------------------------------------

class QuotationRow(BaseModel):
    quote_key: str
    status: str  # "expired" is worked out from valid_until
    customer_name: str
    lead_key: str | None
    customer_key: str | None
    valid_until: date
    total_bdt: int
    created_at: datetime


class QuotationLine(BaseModel):
    sku: str
    product: str
    quantity: int
    unit_price_minor: int
    line_total_minor: int


class Quotation(QuotationRow):
    phone_last4: str | None
    subtotal_minor: int
    discount_minor: int
    total_minor: int
    note: str
    sent_at: datetime | None
    accepted_at: datetime | None
    order_key: str | None
    lines: list[QuotationLine]


class CatalogItem(BaseModel):
    sku: str
    product: str
    price_minor: int
    in_stock: int


class ShareLink(BaseModel):
    quote_key: str
    url: str | None  # None until BIZPILOT_PUBLIC_APP_URL is configured
    expires_at: datetime | None
    customer_name: str
    total_minor: int
    valid_until: date


class PublicQuotationLine(BaseModel):
    product: str
    quantity: int
    unit_price_minor: int
    line_total_minor: int


class PublicQuotation(BaseModel):
    """What a link holder may see. No customer name, phone or stock."""

    shop_name: str
    contact_info: str
    delivery_info: str
    quote_key: str
    status: str
    valid_until: date
    note: str
    subtotal_minor: int
    discount_minor: int
    total_minor: int
    lines: list[PublicQuotationLine]


def display_status(status: str, valid_until: date, today: date) -> str:
    return "expired" if status in ("approved", "sent") and valid_until < today else status


def taka(minor: int) -> str:
    whole, paisa = divmod(minor, 100)
    return f"{whole:,}.{paisa:02d}" if paisa else f"{whole:,}"


# --- Reading prices and people -----------------------------------------------------

_CATALOG = """
    SELECT v.id, v.sku, p.name AS product_name, v.name AS variant_name, v.base_price_minor,
        COALESCE((SELECT SUM(b.quantity) FROM inventory_balances b
                  WHERE b.tenant_id = v.tenant_id AND b.variant_id = v.id), 0) AS in_stock
    FROM product_variants v JOIN products p ON p.tenant_id = v.tenant_id AND p.id = v.product_id
    WHERE v.tenant_id = :t AND v.active AND p.active AND v.base_price_minor IS NOT NULL
"""


def _priced(connection: Connection, tenant: UUID, skus: list[str]) -> dict[str, dict]:
    rows = connection.execute(text(_CATALOG + " AND upper(v.sku) = ANY(CAST(:skus AS text[]))"),
                              {"t": tenant, "skus": [s.strip().upper() for s in skus]}).mappings()
    return {row["sku"].upper(): dict(row) for row in rows}


def _lead(connection: Connection, tenant: UUID, key: str, lock: bool = False):
    row = connection.execute(
        text("SELECT id, lead_key, display_name, customer_id, status FROM leads "
             "WHERE tenant_id = :t AND lead_key = :k" + (" FOR UPDATE" if lock else "")),  # nosec B608
        {"t": tenant, "k": key.strip().upper()}).mappings().one_or_none()
    if row is None:
        raise QuotationRejected(f"Lead {key} was not found.")
    return row


def _customer(connection: Connection, tenant: UUID, key: str):
    row = connection.execute(
        text("SELECT id, customer_key, display_name FROM customers "
             "WHERE tenant_id = :t AND upper(customer_key) = :k"),
        {"t": tenant, "k": key.strip().upper()}).mappings().one_or_none()
    if row is None:
        raise QuotationRejected(f"Customer {key} was not found.")
    return row


def build_payload(request: QuoteRequest, catalog: dict[str, dict], name: str, today: date) -> dict:
    """The proposal for a request, priced only from the catalog. Never contains a discount."""
    lines = []
    for wanted in request.lines:
        item = catalog.get(wanted.sku.strip().upper())
        if item is None:
            raise QuotationRejected(f"{wanted.sku} was not found or has no price.")
        lines.append({"sku": item["sku"], "product": f"{item['product_name']} {item['variant_name']}".strip(),
                      "quantity": wanted.quantity, "unit_price_minor": item["base_price_minor"]})
    subtotal = sum(line["quantity"] * line["unit_price_minor"] for line in lines)
    return {"lead_key": request.lead_key, "customer_key": request.customer_key, "customer_name": name,
            "lines": lines, "subtotal_minor": subtotal, "discount_minor": 0, "total_minor": subtotal,
            "valid_until": (today + timedelta(days=request.valid_days)).isoformat(), "note": request.note}


def with_discount(payload: dict, discount_minor: int) -> dict:
    """The same quotation with the owner's discount, or QuotationRejected."""
    if not 0 <= discount_minor <= payload["subtotal_minor"]:
        raise QuotationRejected("The discount must be between 0 and the subtotal.")
    return {**payload, "discount_minor": discount_minor, "total_minor": payload["subtotal_minor"] - discount_minor}


# --- Approved actions (run inside the approval transaction) ------------------------

def apply_draft_quotation(connection: Connection, authority: TenantAuthority, proposal_id: UUID,
                          payload: dict) -> dict:
    draft = DraftQuotationPayload.model_validate(payload)
    tenant, member, today = UUID(authority.tenant_id), UUID(authority.membership_id), shop_today()
    if not today <= draft.valid_until <= today + timedelta(days=MAX_VALID_DAYS):
        raise QuotationRejected("The validity date has passed. Reject this and ask again. Nothing was saved.")
    current = _priced(connection, tenant, [line.sku for line in draft.lines])
    for line in draft.lines:
        item = current.get(line.sku.upper())
        if item is None:
            raise QuotationRejected(f"{line.sku} is no longer for sale. Nothing was saved.")
        if item["base_price_minor"] != line.unit_price_minor:
            raise QuotationRejected(
                f"{line.sku} price changed from BDT {taka(line.unit_price_minor)} to BDT "
                f"{taka(item['base_price_minor'])} since this was proposed. Reject it and ask again. "
                "Nothing was saved.")
    lead = _lead(connection, tenant, draft.lead_key, lock=True) if draft.lead_key else None
    customer = _customer(connection, tenant, draft.customer_key) if draft.customer_key else None
    customer_id = customer["id"] if customer else lead["customer_id"]
    # One number sequence per shop and year; the lock keeps two approvals from sharing a number.
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                       {"k": f"bizpilot-quote:{tenant}"})
    prefix = f"Q-{today.year}-"
    number = connection.execute(text("""
        SELECT COALESCE(MAX(CAST(substr(quote_key, 8) AS integer)), 0) + 1 FROM quotations
        WHERE tenant_id = :t AND quote_key LIKE :p
    """), {"t": tenant, "p": prefix + "%"}).scalar_one()
    quote_id, key = uuid4(), f"{prefix}{number:04d}"
    connection.execute(text("""
        INSERT INTO quotations (id, tenant_id, quote_key, proposal_id, lead_id, customer_id, customer_name,
            valid_until, subtotal_minor, discount_minor, total_minor, note, approved_by_membership_id)
        VALUES (:id, :t, :key, :p, :lead, :customer, :name, :valid, :subtotal, :discount, :total, :note, :m)
    """), {"id": quote_id, "t": tenant, "key": key, "p": proposal_id, "lead": lead["id"] if lead else None,
           "customer": customer_id, "name": (customer or lead)["display_name"], "valid": draft.valid_until,
           "subtotal": draft.subtotal_minor, "discount": draft.discount_minor, "total": draft.total_minor,
           "note": draft.note, "m": member})
    for number, line in enumerate(draft.lines, start=1):
        item = current[line.sku.upper()]
        connection.execute(text("""
            INSERT INTO quotation_items (tenant_id, quotation_id, line_no, variant_id, sku, product_name,
                variant_name, quantity, unit_price_minor, line_total_minor)
            VALUES (:t, :q, :n, :v, :sku, :product, :variant, :quantity, :price, :total)
        """), {"t": tenant, "q": quote_id, "n": number, "v": item["id"], "sku": item["sku"],
               "product": item["product_name"], "variant": item["variant_name"], "quantity": line.quantity,
               "price": line.unit_price_minor, "total": line.quantity * line.unit_price_minor})
    if lead:
        if lead["status"] in ("new", "contacted", "qualified"):
            _set_lead_status(connection, tenant, lead["id"], "quoted")
        add_event(connection, tenant, lead["id"], "updated",
                  f"Quotation {key} approved: BDT {taka(draft.total_minor)}", membership_id=member)
    return {"quote_key": key, "total_minor": draft.total_minor, "valid_until": draft.valid_until.isoformat()}


def _set_lead_status(connection: Connection, tenant: UUID, lead_id: UUID, status: str) -> None:
    connection.execute(text("""
        UPDATE leads SET status = :s, next_follow_up_on = CASE WHEN :won THEN NULL ELSE next_follow_up_on END,
            lost_reason = NULL, record_version = record_version + 1, updated_at = CURRENT_TIMESTAMP
        WHERE tenant_id = :t AND id = :id
    """), {"s": status, "won": status == "won", "t": tenant, "id": lead_id})


def apply_convert_quotation(connection: Connection, authority: TenantAuthority, payload: dict) -> dict:
    """Turn one sent or accepted quotation into one confirmed order. Stock is not reserved."""
    key = ConvertQuotationPayload.model_validate(payload).quote_key
    tenant, member = UUID(authority.tenant_id), UUID(authority.membership_id)
    quote = connection.execute(text("SELECT * FROM quotations WHERE tenant_id = :t AND quote_key = :k FOR UPDATE"),
                               {"t": tenant, "k": key}).mappings().one_or_none()
    if quote is None:
        raise QuotationRejected(f"Quotation {key} was not found.")
    _convertible(key, display_status(quote["status"], quote["valid_until"], shop_today()))
    source = f"quote:{quote['id']}:order"
    customer_id = quote["customer_id"]
    if customer_id is None:
        lead = connection.execute(text("SELECT customer_id FROM leads WHERE tenant_id = :t AND id = :id FOR UPDATE"),
                                  {"t": tenant, "id": quote["lead_id"]}).mappings().one()
        customer_id = lead["customer_id"]
    if customer_id is None:
        customer_id = uuid4()
        connection.execute(text("""
            INSERT INTO customers (id, tenant_id, customer_key, display_name, source_reference, source_version,
                observed_at)
            VALUES (:id, :t, :key, :name, 'bizpilot-quotation', :v, CURRENT_TIMESTAMP)
        """), {"id": customer_id, "t": tenant, "key": f"CUST-{customer_id.hex[:8].upper()}",
               "name": quote["customer_name"], "v": source})
        connection.execute(text("UPDATE leads SET customer_id = :c WHERE tenant_id = :t AND id = :id"),
                           {"c": customer_id, "t": tenant, "id": quote["lead_id"]})
    order_id, order_key = uuid4(), f"ORD-{key}"
    connection.execute(text("""
        INSERT INTO orders (id, tenant_id, customer_id, order_key, order_date, status, total_amount_minor,
            amount_received_minor, currency, source_reference, source_version, observed_at)
        VALUES (:id, :t, :c, :key, :day, 'confirmed', :total, 0, :currency, 'bizpilot-quotation', :v,
            CURRENT_TIMESTAMP)
    """), {"id": order_id, "t": tenant, "c": customer_id, "key": order_key, "day": business_date(),
           "total": quote["total_minor"], "currency": quote["currency"], "v": source})
    items = connection.execute(text("SELECT * FROM quotation_items WHERE tenant_id = :t AND quotation_id = :q "
                                    "ORDER BY line_no"), {"t": tenant, "q": quote["id"]}).mappings().all()
    connection.execute(text("""
        INSERT INTO order_items (id, tenant_id, order_id, line_no, variant_id, sku, product_name, variant_name,
            quantity, unit_price_minor, line_total_minor, source_reference, source_version)
        VALUES (:id, :t, :o, :line_no, :variant_id, :sku, :product_name, :variant_name, :quantity,
            :unit_price_minor, :line_total_minor, 'bizpilot-quotation', :v)
    """), [{**item, "id": uuid4(), "t": tenant, "o": order_id, "v": source} for item in items])
    connection.execute(text("""
        UPDATE quotations SET status = 'converted', order_id = :o, customer_id = :c,
            record_version = record_version + 1, updated_at = CURRENT_TIMESTAMP
        WHERE tenant_id = :t AND id = :id
    """), {"o": order_id, "c": customer_id, "t": tenant, "id": quote["id"]})
    if quote["lead_id"]:
        _set_lead_status(connection, tenant, quote["lead_id"], "won")
        add_event(connection, tenant, quote["lead_id"], "updated", f"Quotation {key} became order {order_key}; won",
                  membership_id=member)
    return {"quote_key": key, "order_key": order_key, "total_minor": quote["total_minor"]}


def _convertible(key: str, status: str) -> None:
    if status not in ("sent", "accepted"):
        reason = {"approved": "has not been shared with the customer yet", "expired": "has expired",
                  "converted": "is already an order", "cancelled": "was cancelled"}[status]
        raise QuotationRejected(f"Quotation {key} {reason}. Nothing was changed.")


# --- Store ---------------------------------------------------------------------------

_ROWS = """
    SELECT q.*, l.lead_key, l.phone_last4, c.customer_key, o.order_key
    FROM quotations q
    LEFT JOIN leads l ON l.tenant_id = q.tenant_id AND l.id = q.lead_id
    LEFT JOIN customers c ON c.tenant_id = q.tenant_id AND c.id = q.customer_id
    LEFT JOIN orders o ON o.tenant_id = q.tenant_id AND o.id = q.order_id
    WHERE q.tenant_id = :t AND (CAST(:key AS text) IS NULL OR q.quote_key = CAST(:key AS text))
    ORDER BY q.created_at DESC, q.id LIMIT 200
"""


def _row(row) -> dict:
    return {**row, "status": display_status(row["status"], row["valid_until"], shop_today()),
            "total_bdt": row["total_minor"] // 100}


@dataclass
class DatabaseQuotationStore:
    engine: Engine

    def _run(self, authority: TenantAuthority, permission: Permission, work: Callable):
        require_permission(authority, permission)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                return work(connection, UUID(authority.tenant_id))
        except SQLAlchemyError as error:
            raise QuotationsUnavailable("Quotations unavailable.") from error

    def list(self, authority: TenantAuthority) -> list[QuotationRow]:
        return self._run(authority, Permission.LEADS_READ, lambda c, t: [
            QuotationRow.model_validate(_row(r))
            for r in c.execute(text(_ROWS), {"t": t, "key": None}).mappings()])

    def get(self, authority: TenantAuthority, quote_key: str) -> Quotation | None:
        def work(connection, tenant):
            row = connection.execute(text(_ROWS), {"t": tenant, "key": quote_key}).mappings().one_or_none()
            if row is None:
                return None
            lines = connection.execute(text("""
                SELECT sku, product_name || ' ' || variant_name AS product, quantity, unit_price_minor,
                    line_total_minor
                FROM quotation_items WHERE tenant_id = :t AND quotation_id = :q ORDER BY line_no
            """), {"t": tenant, "q": row["id"]}).mappings().all()
            return Quotation.model_validate({**_row(row), "lines": [dict(line) for line in lines]})
        return self._run(authority, Permission.LEADS_READ, work)

    def catalog(self, authority: TenantAuthority) -> list[CatalogItem]:
        return self._run(authority, Permission.PRODUCTS_READ, lambda c, t: [
            CatalogItem(sku=r["sku"], product=f"{r['product_name']} {r['variant_name']}",
                        price_minor=r["base_price_minor"], in_stock=r["in_stock"])
            for r in c.execute(text(_CATALOG + " ORDER BY p.name, v.name LIMIT 1000"), {"t": t}).mappings()])

    def prepare(self, authority: TenantAuthority, request: QuoteRequest) -> dict:
        """A priced ``draft_quotation`` payload, or QuotationRejected."""
        def work(connection, tenant):
            if not (request.lead_key or request.customer_key):
                raise QuotationRejected("Choose a lead or a customer first.")
            lead = _lead(connection, tenant, request.lead_key) if request.lead_key else None
            customer = _customer(connection, tenant, request.customer_key) if request.customer_key else None
            clean = request.model_copy(update={"lead_key": lead["lead_key"] if lead else None,
                                               "customer_key": customer["customer_key"] if customer else None})
            return build_payload(clean, _priced(connection, tenant, [line.sku for line in request.lines]),
                                 (customer or lead)["display_name"], shop_today())
        return self._run(authority, Permission.LEADS_LOG, work)

    def pending_payload(self, authority: TenantAuthority, proposal_id: UUID) -> dict:
        """The stored payload of a pending quotation proposal, for adding the owner's discount."""
        def work(connection, tenant):
            payload = connection.execute(text("""
                SELECT payload FROM action_proposals WHERE tenant_id = :t AND id = :id
                  AND action_type = 'draft_quotation' AND status = 'pending' AND expires_at > CURRENT_TIMESTAMP
            """), {"t": tenant, "id": proposal_id}).scalar_one_or_none()
            if payload is None:
                raise QuotationRejected("This quotation is no longer waiting for approval.")
            return payload
        return self._run(authority, Permission.QUOTES_APPROVE, work)

    def conversion_payload(self, authority: TenantAuthority, quote_key: str) -> dict:
        require_permission(authority, Permission.QUOTES_APPROVE)
        quote = self.get(authority, quote_key)
        if quote is None:
            raise QuotationRejected(f"Quotation {quote_key} was not found.")
        _convertible(quote_key, quote.status)
        return {"quote_key": quote_key, "customer_name": quote.customer_name, "total_minor": quote.total_minor}

    def share(self, authority: TenantAuthority, quote_key: str, correlation_id: str) -> ShareLink:
        """A fresh customer link; earlier ones stop working, so a link sent to the wrong person can be
        replaced. The quotation now counts as sent; the owner does the sending."""
        def work(connection, tenant):
            quote = self._locked(connection, tenant, quote_key)
            status = display_status(quote["status"], quote["valid_until"], shop_today())
            if status not in ("approved", "sent", "accepted"):
                raise QuotationRejected(f"Quotation {quote_key} is {status} and cannot be shared.")
            url = expires = None
            if public_app_url():
                token, expires = new_token(), datetime.now(timezone.utc) + LINK_TTL
                connection.execute(text("UPDATE quotation_links SET revoked_at = CURRENT_TIMESTAMP "
                                        "WHERE tenant_id = :t AND quotation_id = :q AND revoked_at IS NULL"),
                                   {"t": tenant, "q": quote["id"]})
                connection.execute(text("""
                    INSERT INTO quotation_links (id, tenant_id, quotation_id, token_hash, created_by_membership_id,
                        expires_at) VALUES (:id, :t, :q, :h, :m, :e)
                """), {"id": uuid4(), "t": tenant, "q": quote["id"], "h": token_hash(token),
                       "m": UUID(authority.membership_id), "e": expires})
                url = f"{public_app_url()}/q/{token}"
            if status == "approved":
                connection.execute(text("""
                    UPDATE quotations SET status = 'sent', sent_at = CURRENT_TIMESTAMP,
                        record_version = record_version + 1, updated_at = CURRENT_TIMESTAMP
                    WHERE tenant_id = :t AND id = :id
                """), {"t": tenant, "id": quote["id"]})
                if quote["lead_id"]:
                    add_event(connection, tenant, quote["lead_id"], "message", f"Shared quotation {quote_key}",
                              membership_id=UUID(authority.membership_id), is_contact=True)
            _audit(connection, authority, "quotation.shared", quote_key, correlation_id, "quotation")
            return ShareLink(quote_key=quote_key, url=url, expires_at=expires, customer_name=quote["customer_name"],
                             total_minor=quote["total_minor"], valid_until=quote["valid_until"])
        return self._run(authority, Permission.QUOTES_APPROVE, work)

    def cancel(self, authority: TenantAuthority, quote_key: str, correlation_id: str) -> None:
        """Stop a quotation. Its customer links stop working at once."""
        def work(connection, tenant):
            quote = self._locked(connection, tenant, quote_key)
            if quote["status"] in ("converted", "cancelled"):
                raise QuotationRejected(f"Quotation {quote_key} is already {quote['status']}.")
            connection.execute(text("""
                UPDATE quotations SET status = 'cancelled', record_version = record_version + 1,
                    updated_at = CURRENT_TIMESTAMP WHERE tenant_id = :t AND id = :id
            """), {"t": tenant, "id": quote["id"]})
            if quote["lead_id"]:
                add_event(connection, tenant, quote["lead_id"], "updated", f"Quotation {quote_key} cancelled",
                          membership_id=UUID(authority.membership_id))
            _audit(connection, authority, "quotation.cancelled", quote_key, correlation_id, "quotation")
        self._run(authority, Permission.QUOTES_APPROVE, work)

    @staticmethod
    def _locked(connection: Connection, tenant: UUID, quote_key: str):
        row = connection.execute(text("SELECT * FROM quotations WHERE tenant_id = :t AND quote_key = :k FOR UPDATE"),
                                 {"t": tenant, "k": quote_key}).mappings().one_or_none()
        if row is None:
            raise QuotationRejected(f"Quotation {quote_key} was not found.")
        return row


# --- Public side (no login) ----------------------------------------------------------

def database_public_quotations(engine: Engine):
    """Reader and accepter for the customer's page, run as the authenticator role."""

    def _call(sql: str, token: str):
        if not TOKEN_PATTERN.fullmatch(token):
            return None
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL ROLE bizpilot_authenticator"))
                return connection.execute(text(sql), {"h": token_hash(token)}).scalar_one_or_none()
        except SQLAlchemyError as error:
            raise QuotationsUnavailable("Quotation page unavailable.") from error

    def read(token: str) -> PublicQuotation | None:
        data = _call("SELECT bizpilot_public_quotation(:h)", token)
        if data is None:
            return None
        quote = PublicQuotation.model_validate(data)
        return quote.model_copy(update={"status": display_status(quote.status, quote.valid_until, shop_today())})

    def accept(token: str) -> str:
        return _call("SELECT bizpilot_accept_quotation(:h)", token) or "not_found"

    return read, accept
