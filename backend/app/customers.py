"""Customer accounts: what a signed-in customer may see in a shop, and the shop's invitations.

A customer is a login with grants in ``customer_links`` and no membership, so every staff
endpoint keeps refusing them. ``CustomerDirectory`` runs as the authenticator role and calls
only the SECURITY DEFINER functions from migration 0027; it never takes a shop's data from
the request. ``DatabaseCustomerInvites`` runs as a member (runtime role, tenant RLS): a member
who may manage leads invites a customer to see their whole history, or revokes a grant.

A quotation or pay link grants that one document only. The whole history of a customer is
granted only by the shop's invitation, so a forwarded link never exposes past purchases.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.business_date import shop_today
from backend.app.database import tenant_transaction
from backend.app.identity import VerifiedIdentity
from backend.app.pay_links import (
    CLAIM_MESSAGES,
    TOKEN_PATTERN,
    ClaimResult,
    PublicInvoice,
    new_token,
    public_app_url,
    public_invoice_from,
    token_hash,
)
from backend.app.quotations import PublicQuotation, display_status
from backend.app.widget import session_hash

INVITE_TTL = timedelta(days=7)

LinkKind = Literal["quote", "pay", "invite"]
LINK_OUTCOMES = ("linked", "already", "not_found", "used", "expired", "wrong_email", "invalid", "denied")
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class CustomerUnavailable(RuntimeError):
    """The customer service could not be reached. Never carries a database error."""


class CustomerRejected(ValueError):
    """A request a member can correct; the message is safe to show."""


# --- What a customer sees (authenticator role, definer functions) ---------------------

class CustomerShop(BaseModel):
    shop_id: UUID
    shop_name: str
    linked_at: datetime


class CustomerQuote(BaseModel):
    quote_key: str
    status: str
    valid_until: date
    total_minor: int
    created_at: datetime
    can_open: bool = False  # the shop has a live link, so the customer can open and accept it


class CustomerOrder(BaseModel):
    order_key: str
    order_date: date
    status: str
    total_minor: int
    received_minor: int
    outstanding_minor: int
    can_open: bool = False  # the shop has a live pay link for it


class CustomerShopView(BaseModel):
    shop_name: str
    contact_info: str
    # False when the login was granted single documents only, never the customer's history.
    full_history: bool
    quotations: list[CustomerQuote]
    orders: list[CustomerOrder]


class CustomerChatMessage(BaseModel):
    role: Literal["customer", "agent", "owner"]
    body: str
    created_at: datetime


class CustomerChats(BaseModel):
    available: bool  # the shop has its chat switched on
    messages: list[CustomerChatMessage]


class LinkResult(BaseModel):
    outcome: Literal["linked", "already", "not_found", "used", "expired", "wrong_email", "invalid", "denied"]
    shop_id: UUID | None = None
    shop_name: str | None = None


@dataclass
class CustomerDirectory:
    engine: Engine  # authenticator-capable engine

    def _rows(self, sql: str, params: dict) -> list[dict]:
        try:
            with self.engine.begin() as connection:
                connection.execute(text("SET LOCAL ROLE bizpilot_authenticator"))
                return [dict(row) for row in connection.execute(text(sql), params).mappings().all()]
        except SQLAlchemyError as error:
            raise CustomerUnavailable("Customer service unavailable.") from error

    @staticmethod
    def _who(identity: VerifiedIdentity) -> dict:
        return {"i": identity.issuer, "s": identity.subject, "at": identity.issued_at}

    def shops(self, identity: VerifiedIdentity) -> list[CustomerShop]:
        rows = self._rows("SELECT shop_id, shop_name, linked_at FROM bizpilot_customer_shops(:i, :s, :at)",
                          self._who(identity))
        return [CustomerShop(**row) for row in rows]

    def view(self, identity: VerifiedIdentity, shop_id: UUID) -> CustomerShopView | None:
        rows = self._rows("SELECT bizpilot_customer_view(:i, :s, :at, :shop) AS view",
                          {**self._who(identity), "shop": shop_id})
        view = rows[0]["view"] if rows else None
        return CustomerShopView(**view) if view else None

    # One document: the shop's live link is found by the definer function and handed straight to
    # the public function in the same transaction, so the customer never holds the link.
    def _document(self, identity: VerifiedIdentity, shop_id: UUID, kind: Literal["quote", "pay"], key: str,
                  call: str, extra: dict | None = None):
        if not _KEY.fullmatch(key or ""):
            return None
        try:
            with self.engine.begin() as connection:
                connection.execute(text("SET LOCAL ROLE bizpilot_authenticator"))
                link = connection.execute(
                    text("SELECT bizpilot_customer_document(:i, :s, :at, :shop, :kind, :key)"),
                    {**self._who(identity), "shop": shop_id, "kind": kind, "key": key}).scalar_one_or_none()
                if link is None:
                    return None
                return connection.execute(text(call), {"h": link, **(extra or {})}).scalar_one_or_none()
        except SQLAlchemyError as error:
            raise CustomerUnavailable("Customer service unavailable.") from error

    def quotation(self, identity: VerifiedIdentity, shop_id: UUID, quote_key: str) -> PublicQuotation | None:
        data = self._document(identity, shop_id, "quote", quote_key, "SELECT bizpilot_public_quotation(:h)")
        if data is None:
            return None
        quote = PublicQuotation.model_validate({**data, "lines": data.get("lines") or []})
        return quote.model_copy(update={"status": display_status(quote.status, quote.valid_until, shop_today())})

    def accept_quotation(self, identity: VerifiedIdentity, shop_id: UUID, quote_key: str) -> str:
        return self._document(identity, shop_id, "quote", quote_key,
                              "SELECT bizpilot_accept_quotation(:h)") or "not_found"

    def invoice(self, identity: VerifiedIdentity, shop_id: UUID, order_key: str) -> PublicInvoice | None:
        data = self._document(identity, shop_id, "pay", order_key, "SELECT bizpilot_public_invoice(:h)")
        return None if data is None else public_invoice_from(data)

    def claim(self, identity: VerifiedIdentity, shop_id: UUID, order_key: str, method: str, trx_id: str,
              sender_last3: str) -> ClaimResult:
        status = self._document(identity, shop_id, "pay", order_key,
                                "SELECT bizpilot_submit_payment_claim(:h, :method, :trx, :last3)",
                                {"method": method, "trx": trx_id, "last3": sender_last3}) or "not_found"
        return ClaimResult(status=status, message=CLAIM_MESSAGES.get(status, CLAIM_MESSAGES["invalid"]))

    # Chat from the customer area: the website chat, started by the login instead of a visitor check.
    def chat_start(self, identity: VerifiedIdentity, shop_id: UUID) -> tuple[str, str]:
        """("started", session token), or why not: "off" or "not_found"."""
        token = secrets.token_urlsafe(16)
        rows = self._rows("SELECT bizpilot_customer_chat_start(:i, :s, :at, :shop, :h) AS status",
                          {**self._who(identity), "shop": shop_id, "h": session_hash(token)})
        status = rows[0]["status"] if rows else "not_found"
        return status, token if status == "started" else ""

    def chat_owns(self, identity: VerifiedIdentity, shop_id: UUID, token: str) -> bool:
        if not TOKEN_PATTERN.fullmatch(token or ""):
            return False
        rows = self._rows("SELECT bizpilot_customer_chat_owns(:i, :s, :at, :shop, :h) AS owns",
                          {**self._who(identity), "shop": shop_id, "h": session_hash(token)})
        return bool(rows and rows[0]["owns"])

    def chats(self, identity: VerifiedIdentity, shop_id: UUID) -> CustomerChats | None:
        rows = self._rows("SELECT bizpilot_customer_chats(:i, :s, :at, :shop) AS chats",
                          {**self._who(identity), "shop": shop_id})
        data = rows[0]["chats"] if rows else None
        return CustomerChats(**data) if data else None

    def link(self, identity: VerifiedIdentity, email: str, kind: LinkKind, token: str) -> LinkResult:
        if kind not in ("quote", "pay", "invite") or not TOKEN_PATTERN.fullmatch(token or ""):
            return LinkResult(outcome="not_found")
        rows = self._rows(
            "SELECT outcome, shop_id, shop_name FROM bizpilot_customer_link(:i, :s, :at, :e, :k, :h)",
            {**self._who(identity), "e": email, "k": kind, "h": token_hash(token)})
        return LinkResult(**rows[0]) if rows else LinkResult(outcome="not_found")


# --- What a shop does (runtime role, tenant RLS) --------------------------------------

class CustomerInviteInput(BaseModel):
    customer_key: str | None = Field(default=None, max_length=40)
    lead_key: str | None = Field(default=None, max_length=40)
    # Optional: only a login with this verified email may accept.
    email: str | None = Field(default=None, max_length=254)

    @field_validator("customer_key", "lead_key")
    @classmethod
    def _key(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip().upper()
        if not _KEY.fullmatch(value):
            raise ValueError("Use the customer or lead key, e.g. CUST-001 or LD-0001.")
        return value

    @field_validator("email")
    @classmethod
    def _email(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip().lower()
        if not _EMAIL.fullmatch(value):
            raise ValueError("Enter a valid email address, or leave it empty.")
        return value

    @model_validator(mode="after")
    def _one_target(self) -> CustomerInviteInput:
        if (self.customer_key is None) == (self.lead_key is None):
            raise ValueError("Invite either a customer or a lead.")
        return self


class CreatedCustomerInvite(BaseModel):
    id: UUID
    invite_url: str
    expires_at: datetime


def customer_invite_url(token: str, base: str | None = None) -> str:
    return f"{base if base is not None else public_app_url()}/my/join/{token}"


def _audit(connection: Connection, authority: TenantAuthority, event: str, target_type: str,
           target_id: str, correlation_id: str) -> None:
    connection.execute(text("""
        INSERT INTO audit_events (id, tenant_id, membership_id, identity_id, event_type,
            target_type, target_id, outcome, correlation_id)
        VALUES (:id, :t, :m, :i, :event, :target_type, :target_id, 'succeeded', :c)
    """), {"id": uuid4(), "t": UUID(authority.tenant_id), "m": UUID(authority.membership_id),
           "i": UUID(authority.identity_id), "event": event, "target_type": target_type,
           "target_id": target_id[:80], "c": correlation_id[:80]})


class PortalLink(BaseModel):
    """A live grant: what one customer login can see of this record."""
    id: UUID
    linked_via: str
    scope: Literal["history", "quotation", "order"]
    document_key: str | None
    created_at: datetime


class PortalInvite(BaseModel):
    id: UUID
    email: str | None
    created_at: datetime
    expires_at: datetime


class PortalAccess(BaseModel):
    links: list[PortalLink]
    invitations: list[PortalInvite]


# Grants on the record itself, or on one of its quotations or orders. Two fixed statements,
# one per kind of record, so nothing is built from input.
_CUSTOMER_LINKS = text("""
    SELECT l.id, l.linked_via, l.created_at, q.quote_key, o.order_key,
           l.quotation_id IS NOT NULL AS on_quote, l.order_id IS NOT NULL AS on_order
      FROM customer_links AS l
      LEFT JOIN quotations AS q ON q.tenant_id = l.tenant_id AND q.id = l.quotation_id
      LEFT JOIN orders AS o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
     WHERE l.tenant_id = :t AND l.revoked_at IS NULL
       AND (l.customer_id = :id OR q.customer_id = :id OR o.customer_id = :id)
     ORDER BY l.created_at DESC
     LIMIT 50
""")
_LEAD_LINKS = text("""
    SELECT l.id, l.linked_via, l.created_at, q.quote_key, NULL AS order_key,
           l.quotation_id IS NOT NULL AS on_quote, false AS on_order
      FROM customer_links AS l
      LEFT JOIN quotations AS q ON q.tenant_id = l.tenant_id AND q.id = l.quotation_id
     WHERE l.tenant_id = :t AND l.revoked_at IS NULL AND (l.lead_id = :id OR q.lead_id = :id)
     ORDER BY l.created_at DESC
     LIMIT 50
""")
_CUSTOMER_INVITES = text("""
    SELECT id, email, created_at, expires_at FROM customer_invitations
     WHERE tenant_id = :t AND customer_id = :id AND status = 'pending' AND expires_at > :now
     ORDER BY created_at DESC LIMIT 20
""")
_LEAD_INVITES = text("""
    SELECT id, email, created_at, expires_at FROM customer_invitations
     WHERE tenant_id = :t AND lead_id = :id AND status = 'pending' AND expires_at > :now
     ORDER BY created_at DESC LIMIT 20
""")


@dataclass
class DatabaseCustomerInvites:
    engine: Engine

    def _run(self, authority: TenantAuthority, work: Callable[[Connection], object]):
        try:
            with tenant_transaction(self.engine, authority) as connection:
                return work(connection)
        except (CustomerRejected, PermissionError):
            raise
        except SQLAlchemyError as error:
            raise CustomerUnavailable("Customer invitations unavailable.") from error

    def invite(self, authority: TenantAuthority, invite: CustomerInviteInput, correlation_id: str,
               now: datetime | None = None) -> CreatedCustomerInvite:
        require_permission(authority, Permission.LEADS_MANAGE)
        base = public_app_url()
        if not base:
            raise CustomerUnavailable("BIZPILOT_PUBLIC_APP_URL is not configured.")
        moment = now or datetime.now(timezone.utc)
        token = new_token()

        def work(connection: Connection) -> CreatedCustomerInvite:
            tenant = UUID(authority.tenant_id)
            if invite.customer_key:
                target = connection.execute(text(
                    "SELECT id FROM customers WHERE tenant_id = :t AND customer_key = :k"),
                    {"t": tenant, "k": invite.customer_key}).scalar_one_or_none()
            else:
                target = connection.execute(text(
                    "SELECT id FROM leads WHERE tenant_id = :t AND lead_key = :k"),
                    {"t": tenant, "k": invite.lead_key}).scalar_one_or_none()
            if target is None:
                raise CustomerRejected(f"{invite.customer_key or invite.lead_key} was not found. Nothing was created.")
            invitation_id = uuid4()
            connection.execute(text("""
                INSERT INTO customer_invitations (id, tenant_id, customer_id, lead_id, email, token_hash,
                    invited_by_membership_id, created_at, expires_at)
                VALUES (:id, :t, :c, :l, :e, :h, :m, :now, :exp)
            """), {"id": invitation_id, "t": tenant,
                   "c": target if invite.customer_key else None, "l": None if invite.customer_key else target,
                   "e": invite.email, "h": token_hash(token), "m": UUID(authority.membership_id),
                   "now": moment, "exp": moment + INVITE_TTL})
            _audit(connection, authority, "customer.invited", "customer_invitation", str(invitation_id),
                   correlation_id)
            return CreatedCustomerInvite(id=invitation_id, invite_url=customer_invite_url(token, base),
                                         expires_at=moment + INVITE_TTL)

        return self._run(authority, work)

    def access(self, authority: TenantAuthority, *, customer_key: str | None = None, lead_key: str | None = None,
               now: datetime | None = None) -> PortalAccess | None:
        """Who can see this customer or lead in the customer portal; None when the record is not found."""
        require_permission(authority, Permission.LEADS_READ)
        target = CustomerInviteInput(customer_key=customer_key, lead_key=lead_key)
        moment = now or datetime.now(timezone.utc)

        def work(connection: Connection) -> PortalAccess | None:
            tenant = UUID(authority.tenant_id)
            if target.customer_key:
                found = connection.execute(text(
                    "SELECT id FROM customers WHERE tenant_id = :t AND customer_key = :k"),
                    {"t": tenant, "k": target.customer_key}).scalar_one_or_none()
                links_sql, invites_sql = _CUSTOMER_LINKS, _CUSTOMER_INVITES
            else:
                found = connection.execute(text(
                    "SELECT id FROM leads WHERE tenant_id = :t AND lead_key = :k"),
                    {"t": tenant, "k": target.lead_key}).scalar_one_or_none()
                links_sql, invites_sql = _LEAD_LINKS, _LEAD_INVITES
            if found is None:
                return None
            params = {"t": tenant, "id": found, "now": moment}
            links = [PortalLink(
                id=row["id"], linked_via=row["linked_via"], created_at=row["created_at"],
                scope="quotation" if row["on_quote"] else "order" if row["on_order"] else "history",
                document_key=row["quote_key"] or row["order_key"],
            ) for row in connection.execute(links_sql, params).mappings()]
            invitations = [PortalInvite(**row) for row in connection.execute(invites_sql, params).mappings()]
            return PortalAccess(links=links, invitations=invitations)

        return self._run(authority, work)

    def revoke_invitation(self, authority: TenantAuthority, invitation_id: UUID, correlation_id: str) -> None:
        require_permission(authority, Permission.LEADS_MANAGE)

        def work(connection: Connection) -> None:
            done = connection.execute(text("""
                UPDATE customer_invitations SET status = 'revoked'
                WHERE tenant_id = :t AND id = :id AND status = 'pending'
            """), {"t": UUID(authority.tenant_id), "id": invitation_id}).rowcount
            if not done:
                raise CustomerRejected("That invitation is not waiting any more. Nothing was changed.")
            _audit(connection, authority, "customer.invitation_revoked", "customer_invitation",
                   str(invitation_id), correlation_id)

        self._run(authority, work)

    def revoke_link(self, authority: TenantAuthority, link_id: UUID, correlation_id: str) -> None:
        """Take a customer's access to this shop's record away; it ends on their next request."""
        require_permission(authority, Permission.LEADS_MANAGE)

        def work(connection: Connection) -> None:
            done = connection.execute(text("""
                UPDATE customer_links SET revoked_at = CURRENT_TIMESTAMP, revoked_by_membership_id = :m
                WHERE tenant_id = :t AND id = :id AND revoked_at IS NULL
            """), {"t": UUID(authority.tenant_id), "id": link_id, "m": UUID(authority.membership_id)}).rowcount
            if not done:
                raise CustomerRejected("That access was already removed. Nothing was changed.")
            _audit(connection, authority, "customer.link_revoked", "customer_link", str(link_id), correlation_id)

        self._run(authority, work)
