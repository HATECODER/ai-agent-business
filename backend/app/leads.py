"""Leads: who is interested, how warm they are, and why.

The score comes only from ``LEAD_SCORE_RULES`` applied to database facts; no model is
involved. Agents and screens change a lead only by proposing ``update_lead``.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, granted_permissions, require_permission
from backend.app.business_date import BUSINESS_TIMEZONE
from backend.app.database import tenant_transaction
from backend.app.timeline import TimelinePage, read_timeline

LeadSource = Literal["walk_in", "phone", "facebook", "whatsapp", "widget", "import"]
LeadStatus = Literal["new", "contacted", "qualified", "quoted", "won", "lost"]
Band = Literal["hot", "warm", "cold"]
OPEN_STATUSES = ("new", "contacted", "qualified", "quoted")
MAX_LEADS = 500
MAX_IMPORT_ROWS = 500
IMPORT_COLUMNS = ("name", "phone", "interest", "expected_value_bdt", "customer_key")
_BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


class LeadsUnavailable(RuntimeError):
    """Lead data could not be read or written."""


class LeadRejected(ValueError):
    """A controlled refusal that is safe to show."""


# --- Score -----------------------------------------------------------------------

@dataclass(frozen=True)
class LeadSignals:
    has_orders: bool = False
    quote_sent: bool = False
    interest_in_stock: bool = False
    days_since_contact: int | None = None  # None: never contacted
    days_since_created: int = 0
    expected_value_minor: int | None = None
    median_order_minor: int | None = None


@dataclass(frozen=True)
class ScoreRule:
    id: str
    label: str
    points: int


HOT, WARM = 60, 30
RECENT_CONTACT_DAYS, SILENT_DAYS = 7, 14
# Tune the points here; the tests pin each rule's condition, not its weight.
LEAD_SCORE_RULES: tuple[ScoreRule, ...] = (
    ScoreRule("repeat_customer", "Has ordered before", 25),
    ScoreRule("interest_in_stock", "The product they want is in stock", 15),
    ScoreRule("recent_contact", f"Contact in the last {RECENT_CONTACT_DAYS} days", 20),
    ScoreRule("quote_sent", "A quotation was sent to them", 20),
    ScoreRule("high_value", "Expected value is at least the shop's median order", 10),
    ScoreRule("silent", f"No contact for {SILENT_DAYS} days", -30),
)


class ScoreReason(BaseModel):
    rule: str
    label: str
    points: int
    applied: bool


def _applies(rule: str, s: LeadSignals) -> bool:
    quiet = s.days_since_contact if s.days_since_contact is not None else s.days_since_created
    return {
        "repeat_customer": s.has_orders,
        "interest_in_stock": s.interest_in_stock,
        "recent_contact": s.days_since_contact is not None and s.days_since_contact <= RECENT_CONTACT_DAYS,
        "quote_sent": s.quote_sent,
        "high_value": bool(s.expected_value_minor and s.median_order_minor
                           and s.expected_value_minor >= s.median_order_minor),
        "silent": quiet >= SILENT_DAYS,
    }[rule]


def score_lead(signals: LeadSignals) -> tuple[int, Band, list[ScoreReason]]:
    reasons = [ScoreReason(rule=r.id, label=r.label, points=r.points, applied=_applies(r.id, signals))
               for r in LEAD_SCORE_RULES]
    score = max(0, min(100, sum(r.points for r in reasons if r.applied)))
    return score, "hot" if score >= HOT else "warm" if score >= WARM else "cold", reasons


_COMMON_WORDS = frozenset({"and", "the", "for", "with", "size", "want", "wants", "lagbe", "chai"})


def _words(value: str) -> set[str]:
    # Split on spaces and punctuation: \w would break Bangla words at their vowel signs.
    parts = re.split(r"[\s!-/:-@\[-`{-~।]+", value.casefold())
    return {w for w in parts if len(w) >= 3 and w not in _COMMON_WORDS}


def interest_in_stock(interest: str, in_stock: list[tuple[str, str]]) -> bool:
    """True when the interest names an in-stock product by a word of its name or its SKU."""
    wanted = _words(interest)
    return any(wanted & _words(name) or sku.casefold() in interest.casefold() for name, sku in in_stock)


# --- Data ------------------------------------------------------------------------

def normalize_phone(value: object) -> str | None:
    digits = re.sub(r"[\s()-]", "", str(value or "").translate(_BANGLA_DIGITS))
    digits = digits.removeprefix("+").removeprefix("88")
    if not digits:
        return None
    if not re.fullmatch(r"01[3-9][0-9]{8}", digits):
        raise ValueError("phone must be a Bangladeshi mobile number like 01712345678")
    return digits


def _one_line(value: object) -> str:
    clean = " ".join(str(value or "").split())
    if re.search(r"[<>\x00-\x1f\x7f]", clean):
        raise ValueError("text cannot contain < or >")
    return clean


class LeadInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str | None = None
    source: LeadSource = "walk_in"
    interest: str = Field(default="", max_length=200)
    expected_value_bdt: int | None = Field(default=None, ge=0, le=100_000_000)
    customer_key: str | None = Field(default=None, max_length=120)

    _text = field_validator("name", "interest", mode="before")(_one_line)
    _phone = field_validator("phone", mode="before")(normalize_phone)
    _key = field_validator("customer_key", mode="before")(lambda v: str(v or "").strip() or None)


class UpdateLeadPayload(BaseModel):
    """An approved change to one lead, bound to the version the proposer saw."""

    lead_key: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9-]+$")
    record_version: int = Field(ge=1)
    lead_name: str = Field(default="", max_length=120)
    status: LeadStatus | None = None
    next_follow_up_on: date | None = None
    owner_membership_id: UUID | None = None
    lost_reason: str = Field(default="", max_length=200)

    _reason = field_validator("lost_reason", mode="before")(_one_line)

    @model_validator(mode="after")
    def _has_change(self) -> "UpdateLeadPayload":
        if self.status is None and self.next_follow_up_on is None and self.owner_membership_id is None:
            raise ValueError("a lead update needs a status, follow-up date or owner")
        if (self.status == "lost") != bool(self.lost_reason):
            raise ValueError("lost_reason is needed for lost, and only for lost")
        if self.status in ("won", "lost") and self.next_follow_up_on is not None:
            raise ValueError("a closed lead has no follow-up date")
        return self


class Lead(BaseModel):
    lead_key: str
    name: str
    phone: str | None  # leads.manage only
    phone_last4: str | None
    source: str
    status: str
    interest: str
    expected_value_bdt: int | None
    customer_key: str | None
    assigned_to: str | None
    assigned_to_you: bool
    next_follow_up_on: date | None
    lost_reason: str | None
    record_version: int
    created_at: datetime
    last_contact_on: date | None
    score: int
    band: Band
    reasons: list[ScoreReason]


class LeadList(BaseModel):
    leads: list[Lead]
    status_counts: dict[str, int]
    # True when the shop has more leads than one list holds; the oldest are left out.
    truncated: bool


class LeadDetail(BaseModel):
    lead: Lead
    timeline: TimelinePage


class ImportResult(BaseModel):
    created: int
    skipped: int
    errors: list[str]


_LEAD_ROWS = """
    SELECT l.*, c.customer_key, m.email AS assignee_email, m.role AS assignee_role,
        EXISTS (SELECT 1 FROM orders o WHERE o.tenant_id = l.tenant_id
                AND o.customer_id = l.customer_id AND o.status IN ('confirmed', 'delivered')) AS has_orders,
        EXISTS (SELECT 1 FROM quotations q WHERE q.tenant_id = l.tenant_id AND q.lead_id = l.id
                AND q.status IN ('sent', 'accepted', 'converted')) AS quote_sent,
        GREATEST(
            (SELECT MAX(e.occurred_at) FROM lead_events e
             WHERE e.tenant_id = l.tenant_id AND e.lead_id = l.id AND e.is_contact),
            (SELECT MAX(i.occurred_at) FROM customer_interactions i
             WHERE i.tenant_id = l.tenant_id AND i.customer_id = l.customer_id)) AS last_contact_at
    FROM leads l
    LEFT JOIN customers c ON c.tenant_id = l.tenant_id AND c.id = l.customer_id
    LEFT JOIN memberships m ON m.tenant_id = l.tenant_id AND m.id = l.owner_membership_id
    WHERE l.tenant_id = :t AND (CAST(:key AS text) IS NULL OR l.lead_key = CAST(:key AS text))
      AND (CAST(:status AS text) IS NULL OR l.status = CAST(:status AS text))
      AND (CAST(:source AS text) IS NULL OR l.source = CAST(:source AS text))
    ORDER BY l.updated_at DESC, l.id LIMIT :n
"""


def _shop_date(moment: datetime) -> date:
    return moment.astimezone(BUSINESS_TIMEZONE).date()


def read_leads(connection: Connection, authority: TenantAuthority, today: date, *, key: str | None = None,
               status: str | None = None, source: str | None = None, limit: int = MAX_LEADS) -> list[Lead]:
    """Scored leads, most recently changed first."""
    tenant = UUID(authority.tenant_id)
    rows = connection.execute(text(_LEAD_ROWS), {
        "t": tenant, "key": key, "status": status, "source": source, "n": limit}).mappings().all()
    if not rows:
        return []
    in_stock = [(r["name"], r["sku"]) for r in connection.execute(text("""
        SELECT p.name, v.sku FROM product_variants v
        JOIN products p ON p.tenant_id = v.tenant_id AND p.id = v.product_id
        WHERE v.tenant_id = :t AND v.active AND p.active AND EXISTS (
            SELECT 1 FROM inventory_balances b
            WHERE b.tenant_id = v.tenant_id AND b.variant_id = v.id AND b.quantity > 0)
    """), {"t": tenant}).mappings()]
    median = connection.execute(text("""
        SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY total_amount_minor) FROM orders
        WHERE tenant_id = :t AND status IN ('confirmed', 'delivered')
    """), {"t": tenant}).scalar_one()
    granted = granted_permissions(authority)
    return [_lead(row, authority, granted, today, in_stock, int(median) if median else None) for row in rows]


def _lead(row, authority: TenantAuthority, granted, today: date, in_stock, median: int | None) -> Lead:
    contact = _shop_date(row["last_contact_at"]) if row["last_contact_at"] else None
    score, band, reasons = score_lead(LeadSignals(
        has_orders=row["has_orders"], quote_sent=row["quote_sent"],
        interest_in_stock=interest_in_stock(row["interest"], in_stock),
        days_since_contact=(today - contact).days if contact else None,
        days_since_created=(today - _shop_date(row["created_at"])).days,
        expected_value_minor=row["expected_value_minor"], median_order_minor=median))
    assignee = None
    if row["owner_membership_id"]:
        shows_email = Permission.MEMBERS_READ in granted
        assignee = (row["assignee_email"] if shows_email else None) or str(row["assignee_role"])
    value = row["expected_value_minor"]
    return Lead(
        lead_key=row["lead_key"], name=row["display_name"],
        phone=row["phone"] if Permission.LEADS_MANAGE in granted else None,
        phone_last4=row["phone_last4"], source=row["source"], status=row["status"],
        interest=row["interest"], expected_value_bdt=value // 100 if value is not None else None,
        customer_key=row["customer_key"], assigned_to=assignee,
        assigned_to_you=str(row["owner_membership_id"]) == authority.membership_id,
        next_follow_up_on=row["next_follow_up_on"], lost_reason=row["lost_reason"],
        record_version=row["record_version"], created_at=row["created_at"], last_contact_on=contact,
        score=score, band=band, reasons=reasons)


def add_event(connection: Connection, tenant_id: UUID, lead_id: UUID, kind: str, detail: str,
              *, membership_id: UUID | None, is_contact: bool = False) -> None:
    connection.execute(text("""
        INSERT INTO lead_events (id, tenant_id, lead_id, kind, detail, is_contact, membership_id)
        VALUES (:id, :t, :l, :k, :d, :c, :m)
    """), {"id": uuid4(), "t": tenant_id, "l": lead_id, "k": kind, "d": detail[:300],
           "c": is_contact, "m": membership_id})


def _insert_lead(connection: Connection, authority: TenantAuthority, lead: LeadInput) -> str:
    """Add one lead, or raise LeadRejected when an open lead already has this phone."""
    tenant = UUID(authority.tenant_id)
    customer_id = None
    if lead.customer_key:
        customer_id = connection.execute(
            text("SELECT id FROM customers WHERE tenant_id = :t AND upper(customer_key) = :k"),
            {"t": tenant, "k": lead.customer_key.upper()}).scalar_one_or_none()
        if customer_id is None:
            raise LeadRejected(f"Customer {lead.customer_key} was not found.")
    if lead.phone:
        # Serialize per phone, so two people adding the same caller cannot both succeed.
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                           {"k": f"bizpilot-lead:{tenant}:{lead.phone}"})
        existing = connection.execute(text("""
            SELECT lead_key FROM leads
            WHERE tenant_id = :t AND phone = :p AND status NOT IN ('won', 'lost') LIMIT 1
        """), {"t": tenant, "p": lead.phone}).scalar_one_or_none()
        if existing:
            raise LeadRejected(f"{existing} is already open for this phone number.")
    lead_id = uuid4()
    key = f"LD-{lead_id.hex[:8].upper()}"
    connection.execute(text("""
        INSERT INTO leads (id, tenant_id, lead_key, customer_id, display_name, phone, phone_last4, source,
            interest, expected_value_minor)
        VALUES (:id, :t, :key, :c, :name, :phone, :last4, :source, :interest, :value)
    """), {"id": lead_id, "t": tenant, "key": key, "c": customer_id, "name": lead.name, "phone": lead.phone,
           "last4": lead.phone[-4:] if lead.phone else None, "source": lead.source, "interest": lead.interest,
           "value": lead.expected_value_bdt * 100 if lead.expected_value_bdt is not None else None})
    add_event(connection, tenant, lead_id, "created", f"Added from {lead.source.replace('_', ' ')}",
              membership_id=UUID(authority.membership_id))
    return key


def apply_lead_update(connection: Connection, authority: TenantAuthority, payload: dict) -> dict:
    """Runs inside the approval transaction."""
    change = UpdateLeadPayload.model_validate(payload)
    tenant = UUID(authority.tenant_id)
    lead = connection.execute(text("SELECT * FROM leads WHERE tenant_id = :t AND lead_key = :k FOR UPDATE"),
                              {"t": tenant, "k": change.lead_key}).mappings().one_or_none()
    if lead is None:
        raise LeadRejected(f"Lead {change.lead_key} was not found. Nothing was changed.")
    if lead["record_version"] != change.record_version:
        raise LeadRejected(f"Lead {change.lead_key} changed since this was proposed. Reject it and try again. "
                           "Nothing was changed.")
    if change.owner_membership_id and not connection.execute(
            text("SELECT 1 FROM memberships WHERE tenant_id = :t AND id = :m AND status = 'active'"),
            {"t": tenant, "m": change.owner_membership_id}).scalar_one_or_none():
        raise LeadRejected("That member no longer has access. Nothing was changed.")
    status = change.status or lead["status"]
    closed = status in ("won", "lost")
    follow_up = None if closed else change.next_follow_up_on or lead["next_follow_up_on"]
    connection.execute(text("""
        UPDATE leads SET status = :status, next_follow_up_on = :follow_up, lost_reason = :reason,
            owner_membership_id = :owner, record_version = record_version + 1, updated_at = CURRENT_TIMESTAMP
        WHERE tenant_id = :t AND id = :id
    """), {"status": status, "follow_up": follow_up, "reason": change.lost_reason or None if closed else None,
           "owner": change.owner_membership_id or lead["owner_membership_id"], "t": tenant, "id": lead["id"]})
    notes = []
    if change.status and change.status != lead["status"]:
        notes.append(f"{lead['status']} → {change.status}"
                     + (f" ({change.lost_reason})" if change.lost_reason else ""))
    if follow_up and follow_up != lead["next_follow_up_on"]:
        notes.append(f"Follow up on {follow_up.isoformat()}")
    if change.owner_membership_id:
        notes.append("Assigned to a member")
    add_event(connection, tenant, lead["id"], "updated", "; ".join(notes) or "No visible change",
              membership_id=UUID(authority.membership_id), is_contact=change.status == "contacted")
    return {"lead_key": change.lead_key, "status": status,
            "next_follow_up_on": follow_up.isoformat() if follow_up else None}


@dataclass
class DatabaseLeadStore:
    engine: Engine

    def list(self, authority: TenantAuthority, today: date, *, status: str | None = None,
             source: str | None = None, band: str | None = None) -> LeadList:
        require_permission(authority, Permission.LEADS_READ)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                leads = read_leads(connection, authority, today, status=status, source=source,
                                   limit=MAX_LEADS + 1)
                counts = connection.execute(
                    text("SELECT status, COUNT(*) AS n FROM leads WHERE tenant_id = :t GROUP BY status"),
                    {"t": UUID(authority.tenant_id)}).mappings().all()
        except SQLAlchemyError as error:
            raise LeadsUnavailable("Leads unavailable.") from error
        shown = [lead for lead in leads[:MAX_LEADS] if band is None or lead.band == band]
        shown.sort(key=lambda lead: (-lead.score, lead.lead_key))
        return LeadList(leads=shown, status_counts={r["status"]: r["n"] for r in counts},
                        truncated=len(leads) > MAX_LEADS)

    def detail(self, authority: TenantAuthority, lead_key: str, today: date,
               before: str | None = None) -> LeadDetail | None:
        require_permission(authority, Permission.LEADS_READ)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                leads = read_leads(connection, authority, today, key=lead_key.strip().upper(), limit=1)
                if not leads:
                    return None
                ids = connection.execute(
                    text("SELECT id, customer_id FROM leads WHERE tenant_id = :t AND lead_key = :k"),
                    {"t": UUID(authority.tenant_id), "k": leads[0].lead_key}).mappings().one()
                timeline = read_timeline(connection, authority, customer_id=ids["customer_id"],
                                         lead_id=ids["id"], before=before)
        except SQLAlchemyError as error:
            raise LeadsUnavailable("Leads unavailable.") from error
        return LeadDetail(lead=leads[0], timeline=timeline)

    def customer_timeline(self, authority: TenantAuthority, customer_key: str,
                          before: str | None = None) -> tuple[str, TimelinePage] | None:
        """(display name, page) for one customer, or None when the key is unknown."""
        require_permission(authority, Permission.CUSTOMER_DETAILS_READ)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                customer = connection.execute(
                    text("SELECT id, display_name FROM customers WHERE tenant_id = :t AND customer_key = :k"),
                    {"t": UUID(authority.tenant_id), "k": customer_key}).mappings().one_or_none()
                if customer is None:
                    return None
                return customer["display_name"], read_timeline(connection, authority,
                                                               customer_id=customer["id"], before=before)
        except SQLAlchemyError as error:
            raise LeadsUnavailable("Customer timeline unavailable.") from error

    def create(self, authority: TenantAuthority, lead: LeadInput, correlation_id: str) -> str:
        require_permission(authority, Permission.LEADS_MANAGE)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                key = _insert_lead(connection, authority, lead)
                _audit(connection, authority, "lead.created", key, correlation_id)
                return key
        except SQLAlchemyError as error:
            raise LeadsUnavailable("Lead could not be saved.") from error

    def import_rows(self, authority: TenantAuthority, leads: list[LeadInput],
                    correlation_id: str) -> ImportResult:
        """Add every row in one transaction. Rows whose phone already has an open lead are skipped."""
        require_permission(authority, Permission.LEADS_MANAGE)
        created, notes = 0, []
        try:
            with tenant_transaction(self.engine, authority) as connection:
                for number, lead in enumerate(leads, start=2):
                    try:
                        _insert_lead(connection, authority, lead)
                        created += 1
                    except LeadRejected as error:
                        notes.append(f"Row {number}: {error}")
                _audit(connection, authority, "lead.imported", str(created), correlation_id)
        except SQLAlchemyError as error:
            raise LeadsUnavailable("Leads could not be imported.") from error
        return ImportResult(created=created, skipped=len(notes), errors=notes[:50])

    def log_contact(self, authority: TenantAuthority, lead_key: str, kind: str, note: str) -> bool:
        """Record a call, message or note. Returns False when the lead is unknown."""
        require_permission(authority, Permission.LEADS_LOG)
        tenant = UUID(authority.tenant_id)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                lead_id = connection.execute(
                    text("SELECT id FROM leads WHERE tenant_id = :t AND lead_key = :k"),
                    {"t": tenant, "k": lead_key.strip().upper()}).scalar_one_or_none()
                if lead_id is None:
                    return False
                add_event(connection, tenant, lead_id, kind, note, is_contact=kind != "note",
                          membership_id=UUID(authority.membership_id))
                return True
        except SQLAlchemyError as error:
            raise LeadsUnavailable("The note could not be saved.") from error


def _audit(connection: Connection, authority: TenantAuthority, event: str, target: str,
           correlation_id: str, target_type: str = "lead") -> None:
    connection.execute(text("""
        INSERT INTO audit_events (id, tenant_id, membership_id, identity_id, event_type, target_type,
            target_id, outcome, correlation_id)
        VALUES (:id, :t, :m, :i, :event, :kind, :target, 'succeeded', :c)
    """), {"id": uuid4(), "t": UUID(authority.tenant_id), "m": UUID(authority.membership_id),
           "i": UUID(authority.identity_id), "event": event, "kind": target_type, "target": target, "c": correlation_id[:80]})


# --- CSV -------------------------------------------------------------------------

def parse_leads_csv(content: bytes) -> list[LeadInput]:
    """Rows of an already checked upload, or LeadRejected listing every problem. Nothing is guessed."""
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        header = [str(name or "").strip().casefold() for name in reader.fieldnames or []]
        if "name" not in header or not set(header) <= set(IMPORT_COLUMNS) or len(set(header)) != len(header):
            raise LeadRejected("The first line must be: " + ",".join(IMPORT_COLUMNS))
        reader.fieldnames = header
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error) as error:
        raise LeadRejected("The file is not a valid UTF-8 CSV.") from error
    if not rows or len(rows) > MAX_IMPORT_ROWS:
        raise LeadRejected(f"The file must have 1 to {MAX_IMPORT_ROWS} leads.")
    leads, problems = [], []
    for number, row in enumerate(rows, start=2):
        if None in row or None in row.values():
            problems.append(f"Row {number}: wrong number of columns")
            continue
        # A leading "+" is normal for phones; anywhere else it could be a spreadsheet formula.
        if any(v.strip().startswith(("=", "+", "-", "@")) for k, v in row.items() if k != "phone"):
            problems.append(f"Row {number}: a value cannot start with = + - or @")
            continue
        try:
            leads.append(LeadInput(**{**row, "expected_value_bdt": row.get("expected_value_bdt") or None},
                                   source="import"))
        except ValidationError as error:
            first = error.errors()[0]
            problems.append(f"Row {number}: {first['loc'][0]}: {first['msg'].removeprefix('Value error, ')}")
    if problems:
        more = f" (and {len(problems) - 10} more)" if len(problems) > 10 else ""
        raise LeadRejected("Nothing was imported. " + "; ".join(problems[:10]) + more)
    return leads
