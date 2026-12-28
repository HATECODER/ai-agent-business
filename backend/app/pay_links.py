"""Invoice pay page: payment settings, secret pay links and customer payment claims.

BizPilot never moves money and never declares a payment successful. A customer opens a
pay link, pays the shop directly by bKash or Nagad (or chooses cash on delivery) and
files a claim. An owner or admin checks the transaction in their own statement, then
turns the claim into a ``record_payment`` proposal or dismisses it.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.database import tenant_transaction

LINK_TTL = timedelta(days=30)
TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{22}$")  # 16 random bytes, URL-safe base64
PAY_LINK_PLACEHOLDER = "[pay link]"
CLAIM_MESSAGES = {
    "received": "Thank you. The shop will check your payment and confirm it.",
    "not_found": "This payment link is not valid or has expired. Ask the shop for a new one.",
    "paid": "This invoice is already paid in full. Thank you!",
    "method_off": "The shop does not accept that payment option.",
    "invalid": "Check the transaction ID (8 to 12 letters and numbers) and the last 3 digits of your number.",
    "limit": "This link already has 3 payment reports. Please contact the shop.",
    "duplicate": "This transaction ID was already reported.",
}


class PayUnavailable(RuntimeError):
    """Pay data could not be read or written."""


class PayRejected(ValueError):
    """A controlled refusal that is safe to show."""


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(16)


def public_app_url() -> str:
    """Where customers open pay links (the web app's origin), or "" when not configured."""
    value = os.getenv("BIZPILOT_PUBLIC_APP_URL", "").strip().rstrip("/")
    return value if value.startswith("https://") or value.startswith("http://localhost") else ""


def pay_url(token: str, base: str | None = None) -> str:
    return f"{base if base is not None else public_app_url()}/pay/{token}"


# --- Payment settings ------------------------------------------------------

_BD_MOBILE = r"^01[3-9][0-9]{8}$"


class PaymentSettingsInput(BaseModel):
    bkash_number: str | None = Field(default=None, pattern=_BD_MOBILE)
    bkash_type: Literal["payment", "send_money"] = "payment"
    nagad_number: str | None = Field(default=None, pattern=_BD_MOBILE)
    cod_enabled: bool = False
    pay_note: str = Field(default="", max_length=200)

    @field_validator("bkash_number", "nagad_number", mode="before")
    @classmethod
    def _digits(cls, value):
        if value is None:
            return None
        digits = re.sub(r"[\s-]", "", str(value)).removeprefix("+88")
        return digits or None

    @field_validator("pay_note")
    @classmethod
    def _one_line(cls, value: str) -> str:
        return " ".join(value.split())


class PaymentSettings(PaymentSettingsInput):
    updated_at: datetime | None = None


@dataclass
class DatabasePaymentSettingsStore:
    engine: Engine

    def get(self, authority: TenantAuthority) -> PaymentSettings:
        require_permission(authority, Permission.FINANCE_SUMMARY_READ)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                row = connection.execute(text("""
                    SELECT bkash_number, bkash_type, nagad_number, cod_enabled, pay_note, updated_at
                    FROM payment_settings WHERE tenant_id = :t
                """), {"t": UUID(authority.tenant_id)}).mappings().one_or_none()
        except SQLAlchemyError as error:
            raise PayUnavailable("Payment settings unavailable.") from error
        return PaymentSettings.model_validate(dict(row)) if row else PaymentSettings()

    def save(self, authority: TenantAuthority, settings: PaymentSettingsInput,
             correlation_id: str) -> PaymentSettings:
        # Where customers send money: only owners and admins may change it.
        require_permission(authority, Permission.FINANCE_RECORD_PAYMENT)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                row = connection.execute(text("""
                    INSERT INTO payment_settings (tenant_id, bkash_number, bkash_type, nagad_number,
                        cod_enabled, pay_note, updated_by_membership_id)
                    VALUES (:t, :bkash_number, :bkash_type, :nagad_number, :cod_enabled, :pay_note, :m)
                    ON CONFLICT (tenant_id) DO UPDATE SET
                        bkash_number = EXCLUDED.bkash_number, bkash_type = EXCLUDED.bkash_type,
                        nagad_number = EXCLUDED.nagad_number, cod_enabled = EXCLUDED.cod_enabled,
                        pay_note = EXCLUDED.pay_note,
                        updated_by_membership_id = EXCLUDED.updated_by_membership_id,
                        updated_at = CURRENT_TIMESTAMP
                    RETURNING bkash_number, bkash_type, nagad_number, cod_enabled, pay_note, updated_at
                """), {**settings.model_dump(), "t": UUID(authority.tenant_id),
                       "m": UUID(authority.membership_id)}).mappings().one()
                _audit(connection, authority, "payment_settings.updated", "payment_settings",
                       authority.tenant_id, correlation_id)
        except SQLAlchemyError as error:
            raise PayUnavailable("Payment settings unavailable.") from error
        return PaymentSettings.model_validate(dict(row))


def _audit(connection: Connection, authority: TenantAuthority, event: str, target_type: str,
           target_id: str, correlation_id: str) -> None:
    connection.execute(text("""
        INSERT INTO audit_events (id, tenant_id, membership_id, identity_id, event_type,
            target_type, target_id, outcome, correlation_id)
        VALUES (:id, :t, :m, :i, :event, :target_type, :target_id, 'succeeded', :c)
    """), {"id": uuid4(), "t": UUID(authority.tenant_id), "m": UUID(authority.membership_id),
           "i": UUID(authority.identity_id), "event": event, "target_type": target_type,
           "target_id": target_id[:80], "c": correlation_id[:80]})


# --- Pay links -----------------------------------------------------------------

class PayLink(BaseModel):
    order_key: str
    url: str
    expires_at: datetime
    outstanding_bdt: int


def insert_pay_link(connection: Connection, authority: TenantAuthority, order_key: str,
                    now: datetime | None = None) -> PayLink:
    """Create a link in the caller's transaction. Raises PayRejected when nothing is due."""
    order = connection.execute(text("""
        SELECT id, order_key, total_amount_minor - amount_received_minor AS owed, status
        FROM orders WHERE tenant_id = :t AND upper(order_key) = :k
    """), {"t": UUID(authority.tenant_id), "k": order_key.strip().upper()}).mappings().one_or_none()
    if order is None or order["status"] not in ("confirmed", "delivered"):
        raise PayRejected(f"Order {order_key} was not found or is not confirmed or delivered.")
    if order["owed"] <= 0:
        raise PayRejected(f"Order {order['order_key']} is already paid in full.")
    token = new_token()
    expires = (now or datetime.now(timezone.utc)) + LINK_TTL
    connection.execute(text("""
        INSERT INTO invoice_links (id, tenant_id, order_id, token_hash, created_by_membership_id, expires_at)
        VALUES (:id, :t, :o, :h, :m, :e)
    """), {"id": uuid4(), "t": UUID(authority.tenant_id), "o": order["id"], "h": token_hash(token),
           "m": UUID(authority.membership_id), "e": expires})
    return PayLink(order_key=order["order_key"], url=pay_url(token), expires_at=expires,
                   outstanding_bdt=order["owed"] // 100)


def database_pay_link_creator(engine: Engine) -> Callable[[TenantAuthority, str, str], PayLink]:
    def create(authority: TenantAuthority, order_key: str, correlation_id: str) -> PayLink:
        require_permission(authority, Permission.FINANCE_RECORD_PAYMENT)
        if not public_app_url():
            raise PayUnavailable("BIZPILOT_PUBLIC_APP_URL is not configured.")
        try:
            with tenant_transaction(engine, authority) as connection:
                link = insert_pay_link(connection, authority, order_key)
                _audit(connection, authority, "pay_link.created", "order", link.order_key, correlation_id)
        except SQLAlchemyError as error:
            raise PayUnavailable("Pay link unavailable.") from error
        return link
    return create


# --- Public side (no login) --------------------------------------------------------

class PublicInvoiceLine(BaseModel):
    product: str
    quantity: int
    line_total_bdt: int


class PublicInvoice(BaseModel):
    """What a pay-link holder may see: the shop, the bill and how to pay. No customer data."""

    shop_name: str
    contact_info: str
    invoice_number: str
    order_date: date
    total_bdt: int
    received_bdt: int
    outstanding_bdt: int
    expires_at: datetime
    lines: list[PublicInvoiceLine]
    bkash_number: str | None
    bkash_type: str | None
    nagad_number: str | None
    cod_enabled: bool
    pay_note: str
    pending_claim: bool


class ClaimInput(BaseModel):
    token: str = Field(min_length=22, max_length=22)
    method: Literal["bkash", "nagad", "cod"]
    trx_id: str = Field(default="", max_length=20)
    sender_last3: str = Field(default="", max_length=3)


class ClaimResult(BaseModel):
    status: str
    message: str


def public_invoice_from(data: dict) -> PublicInvoice:
    """The pay page's view of ``bizpilot_public_invoice``'s result."""
    return PublicInvoice(
        shop_name=data["shop_name"], contact_info=data["contact_info"],
        invoice_number=data["invoice_number"], order_date=data["order_date"],
        total_bdt=data["total_minor"] // 100, received_bdt=data["received_minor"] // 100,
        outstanding_bdt=max(data["outstanding_minor"], 0) // 100, expires_at=data["expires_at"],
        lines=[PublicInvoiceLine(product=line["product"], quantity=line["quantity"],
                                 line_total_bdt=line["line_total_minor"] // 100)
               for line in data["lines"]],
        bkash_number=data["bkash_number"], bkash_type=data["bkash_type"],
        nagad_number=data["nagad_number"], cod_enabled=data["cod_enabled"],
        pay_note=data["pay_note"], pending_claim=data["pending_claim"])


def database_public_pay(engine: Engine):
    """Reader and claim writer for the public pay page, run as the authenticator role."""

    def read(token: str) -> PublicInvoice | None:
        if not TOKEN_PATTERN.fullmatch(token):
            return None
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL ROLE bizpilot_authenticator"))
                data = connection.execute(text("SELECT bizpilot_public_invoice(:h)"),
                                          {"h": token_hash(token)}).scalar_one_or_none()
        except SQLAlchemyError as error:
            raise PayUnavailable("Pay page unavailable.") from error
        return None if data is None else public_invoice_from(data)

    def claim(claim: ClaimInput) -> ClaimResult:
        if not TOKEN_PATTERN.fullmatch(claim.token):
            return ClaimResult(status="not_found", message=CLAIM_MESSAGES["not_found"])
        try:
            with engine.begin() as connection:
                connection.execute(text("SET LOCAL ROLE bizpilot_authenticator"))
                status = connection.execute(
                    text("SELECT bizpilot_submit_payment_claim(:h, :method, :trx, :last3)"),
                    {"h": token_hash(claim.token), "method": claim.method,
                     "trx": claim.trx_id, "last3": claim.sender_last3}).scalar_one()
        except SQLAlchemyError as error:
            raise PayUnavailable("Pay page unavailable.") from error
        return ClaimResult(status=status, message=CLAIM_MESSAGES.get(status, CLAIM_MESSAGES["invalid"]))

    return read, claim


# --- Owner side: claims -------------------------------------------------------------

class PaymentClaim(BaseModel):
    id: UUID
    order_key: str
    customer_key: str
    method: str
    amount_bdt: int
    outstanding_bdt: int
    trx_id: str | None
    sender_last3: str | None
    created_at: datetime


@dataclass
class DatabaseClaimStore:
    engine: Engine

    def list_pending(self, authority: TenantAuthority) -> list[PaymentClaim]:
        require_permission(authority, Permission.FINANCE_SUMMARY_READ)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                rows = connection.execute(text("""
                    SELECT pc.id, o.order_key, c.customer_key, pc.method, pc.amount_minor,
                        o.total_amount_minor - o.amount_received_minor AS owed,
                        pc.trx_id, pc.sender_last3, pc.created_at
                    FROM payment_claims pc
                    JOIN orders o ON o.tenant_id = pc.tenant_id AND o.id = pc.order_id
                    JOIN customers c ON c.tenant_id = o.tenant_id AND c.id = o.customer_id
                    WHERE pc.tenant_id = :t AND pc.status = 'pending'
                    ORDER BY pc.created_at LIMIT 50
                """), {"t": UUID(authority.tenant_id)}).mappings().all()
        except SQLAlchemyError as error:
            raise PayUnavailable("Payment claims unavailable.") from error
        return [PaymentClaim(id=r["id"], order_key=r["order_key"], customer_key=r["customer_key"],
                             method=r["method"], amount_bdt=r["amount_minor"] // 100,
                             outstanding_bdt=r["owed"] // 100, trx_id=r["trx_id"],
                             sender_last3=r["sender_last3"], created_at=r["created_at"])
                for r in rows]

    def payment_payload(self, authority: TenantAuthority, claim_id: UUID, today: date) -> dict:
        """A record_payment payload for a pending bKash or Nagad claim."""
        require_permission(authority, Permission.FINANCE_RECORD_PAYMENT)
        claim = next((c for c in self.list_pending(authority) if c.id == claim_id), None)
        if claim is None:
            raise PayRejected("This payment report was not found or was already handled.")
        if claim.method == "cod":
            raise PayRejected("Cash on delivery is not a payment yet. Record it when the cash arrives.")
        if claim.outstanding_bdt <= 0:
            raise PayRejected(f"{claim.order_key} is already paid in full. Dismiss this report.")
        owed = claim.outstanding_bdt * 100
        return {"order_key": claim.order_key, "customer_key": claim.customer_key,
                "amount_minor": min(claim.amount_bdt * 100, owed), "method": claim.method,
                "paid_on": today.isoformat(), "outstanding_before_minor": owed,
                "note": f"Customer reported TrxID {claim.trx_id}, sender ending {claim.sender_last3}",
                "claim_id": str(claim.id)}

    def dismiss(self, authority: TenantAuthority, claim_id: UUID, correlation_id: str) -> None:
        require_permission(authority, Permission.FINANCE_RECORD_PAYMENT)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                updated = connection.execute(text("""
                    UPDATE payment_claims SET status = 'dismissed', decided_at = CURRENT_TIMESTAMP,
                        decided_by_membership_id = :m
                    WHERE tenant_id = :t AND id = :id AND status = 'pending'
                """), {"t": UUID(authority.tenant_id), "m": UUID(authority.membership_id),
                       "id": claim_id}).rowcount
                if not updated:
                    raise PayRejected("This payment report was not found or was already handled.")
                _audit(connection, authority, "payment_claim.dismissed", "payment_claim",
                       str(claim_id), correlation_id)
        except PayRejected:
            raise
        except SQLAlchemyError as error:
            raise PayUnavailable("Payment claims unavailable.") from error


def mark_claim_recorded(connection: Connection, authority: TenantAuthority, claim_id: UUID,
                        proposal_id: UUID, method: str) -> None:
    """Close the claim a recorded payment came from, in the approval's transaction."""
    updated = connection.execute(text("""
        UPDATE payment_claims SET status = 'recorded', decided_at = CURRENT_TIMESTAMP,
            decided_by_membership_id = :m, proposal_id = :p
        WHERE tenant_id = :t AND id = :id AND status = 'pending' AND method = :method
    """), {"t": UUID(authority.tenant_id), "m": UUID(authority.membership_id), "p": proposal_id,
           "id": claim_id, "method": method}).rowcount
    if not updated:
        raise PayRejected("The customer's payment report was already handled.")


def whatsapp_url(message: str) -> str:
    """A wa.me link that opens WhatsApp with the message filled in; the owner picks the chat."""
    from urllib.parse import quote
    return f"https://wa.me/?text={quote(message, safe='')}"
