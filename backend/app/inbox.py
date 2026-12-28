"""The shop's inbox: website chats that a person must answer.

While a ticket is open the database keeps the AI silent (migration 0025). A reply goes to the
visitor's chat page, which asks for new messages; nothing is sent anywhere else.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, granted_permissions, require_permission
from backend.app.database import tenant_transaction
from backend.app.leads import Lead, _audit, add_event, read_leads
from backend.app.timeline import TimelinePage, read_timeline

TICKET_KEY = r"^HT-[0-9A-F]{8}$"
SLOW_REPLY_HOURS = 2
REASONS = {"discount": "Asked for a discount", "complaint": "Has a complaint", "custom_order": "Wants a custom order",
           "human_requested": "Asked for a person", "policy_refusal": "Asked about a payment"}


class InboxUnavailable(RuntimeError):
    """Inbox data could not be read or written."""


class InboxRejected(ValueError):
    """A controlled refusal that is safe to show."""


class Ticket(BaseModel):
    ticket_key: str
    reason: str
    status: str
    opened_at: datetime
    first_reply_at: datetime | None
    resolved_at: datetime | None
    assigned_to: str | None
    assigned_to_you: bool
    lead_key: str | None
    customer_name: str | None
    waiting_minutes: int  # since the visitor asked, or since their newest unanswered message
    needs_reply: bool
    chat_ended: bool  # the visitor's page no longer receives replies
    phone_unverified: bool = False  # linked to an existing lead only by a phone the visitor typed
    verified_customer: bool = False  # started by a signed-in customer from the customer area


class TicketMessage(BaseModel):
    position: int
    role: str
    body: str
    created_at: datetime


class InboxView(BaseModel):
    tickets: list[Ticket]
    open_count: int
    # Over the last 30 days; None until someone has replied.
    median_first_reply_minutes: int | None


class TicketDetail(BaseModel):
    ticket: Ticket
    messages: list[TicketMessage]
    lead: Lead | None
    timeline: TimelinePage


_TICKETS = """
    SELECT h.id, h.session_id, h.ticket_key, h.reason, h.status, h.opened_at, h.first_reply_at, h.resolved_at,
        h.assigned_membership_id, m.email, m.role AS member_role, l.id AS lead_id, l.lead_key, l.customer_id,
        l.display_name, s.expires_at <= CURRENT_TIMESTAMP AS chat_ended, s.phone_matched AS phone_unverified,
        s.identity_id IS NOT NULL AS verified_customer,
        h.status <> 'resolved' AND (last_owner.at IS NULL OR last_customer.at > last_owner.at) AS needs_reply,
        GREATEST(0, floor(EXTRACT(epoch FROM CURRENT_TIMESTAMP - CASE WHEN last_owner.at IS NULL THEN h.opened_at
            ELSE COALESCE(last_customer.at, h.opened_at) END) / 60))::integer AS waiting_minutes
    FROM handoff_tickets h
    JOIN widget_sessions s ON s.tenant_id = h.tenant_id AND s.id = h.session_id
    LEFT JOIN leads l ON l.tenant_id = s.tenant_id AND l.id = s.lead_id
    LEFT JOIN memberships m ON m.tenant_id = h.tenant_id AND m.id = h.assigned_membership_id
    LEFT JOIN LATERAL (SELECT MAX(w.created_at) AS at FROM widget_messages w WHERE w.tenant_id = h.tenant_id
        AND w.session_id = h.session_id AND w.role = 'owner' AND w.created_at >= h.opened_at) last_owner ON true
    LEFT JOIN LATERAL (SELECT MAX(w.created_at) AS at FROM widget_messages w WHERE w.tenant_id = h.tenant_id
        AND w.session_id = h.session_id AND w.role = 'customer') last_customer ON true
    WHERE h.tenant_id = :t AND (CAST(:key AS text) IS NULL OR h.ticket_key = CAST(:key AS text))
    ORDER BY h.status = 'resolved', needs_reply DESC, h.opened_at DESC LIMIT 100
"""


def _ticket(row, authority: TenantAuthority) -> Ticket:
    shows_email = Permission.MEMBERS_READ in granted_permissions(authority)
    assignee = ((row["email"] if shows_email else None) or row["member_role"]) if row["assigned_membership_id"] else None
    return Ticket(**{name: row[name] for name in (
        "ticket_key", "reason", "status", "opened_at", "first_reply_at", "resolved_at", "lead_key",
        "waiting_minutes", "needs_reply", "chat_ended", "phone_unverified", "verified_customer")}, customer_name=row["display_name"], assigned_to=assignee,
        assigned_to_you=str(row["assigned_membership_id"]) == authority.membership_id)


@dataclass
class DatabaseInbox:
    engine: Engine

    def _run(self, authority: TenantAuthority, permission: Permission, work: Callable):
        require_permission(authority, permission)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                return work(connection, UUID(authority.tenant_id))
        except SQLAlchemyError as error:
            raise InboxUnavailable("Inbox unavailable.") from error

    def view(self, authority: TenantAuthority) -> InboxView:
        def work(connection, tenant):
            rows = connection.execute(text(_TICKETS), {"t": tenant, "key": None}).mappings().all()
            stats = connection.execute(text("""
                SELECT COUNT(*) FILTER (WHERE status <> 'resolved') AS open_count,
                    percentile_cont(0.5) WITHIN GROUP (ORDER BY EXTRACT(epoch FROM first_reply_at - opened_at) / 60)
                        FILTER (WHERE first_reply_at IS NOT NULL
                                AND opened_at > CURRENT_TIMESTAMP - INTERVAL '30 days') AS median
                FROM handoff_tickets WHERE tenant_id = :t
            """), {"t": tenant}).mappings().one()
            return InboxView(tickets=[_ticket(r, authority) for r in rows], open_count=stats["open_count"],
                             median_first_reply_minutes=None if stats["median"] is None else round(stats["median"]))
        return self._run(authority, Permission.INBOX_READ, work)

    def detail(self, authority: TenantAuthority, ticket_key: str, today: date) -> TicketDetail | None:
        def work(connection, tenant):
            row = connection.execute(text(_TICKETS), {"t": tenant, "key": ticket_key}).mappings().one_or_none()
            if row is None:
                return None
            messages = connection.execute(text("""
                SELECT position, role, body, created_at FROM widget_messages
                WHERE tenant_id = :t AND session_id = :s ORDER BY position DESC LIMIT 200
            """), {"t": tenant, "s": row["session_id"]}).mappings().all()
            lead = read_leads(connection, authority, today, key=row["lead_key"], limit=1) if row["lead_key"] else []
            timeline = read_timeline(connection, authority, customer_id=row["customer_id"], lead_id=row["lead_id"],
                                     limit=20) if row["lead_id"] else TimelinePage()
            return TicketDetail(ticket=_ticket(row, authority), lead=lead[0] if lead else None,
                                messages=[TicketMessage(**m) for m in reversed(messages)], timeline=timeline)
        return self._run(authority, Permission.INBOX_READ, work)

    def reply(self, authority: TenantAuthority, ticket_key: str, message: str) -> None:
        """Show a member's message in the visitor's chat. Replying to an unassigned ticket takes it."""
        def work(connection, tenant):
            ticket = _open_ticket(connection, tenant, ticket_key)
            member = UUID(authority.membership_id)
            position = connection.execute(text("""
                UPDATE widget_sessions SET last_position = last_position + 1,
                    expires_at = CURRENT_TIMESTAMP + INTERVAL '24 hours'
                WHERE tenant_id = :t AND id = :s AND expires_at > CURRENT_TIMESTAMP RETURNING last_position
            """), {"t": tenant, "s": ticket["session_id"]}).scalar_one_or_none()
            if position is None:
                raise InboxRejected("This visitor's chat has ended, so they would not see a reply. "
                                    "Call them if they left a number.")
            connection.execute(text("""
                INSERT INTO widget_messages (tenant_id, session_id, position, role, body, membership_id)
                VALUES (:t, :s, :p, 'owner', :body, :m)
            """), {"t": tenant, "s": ticket["session_id"], "p": position, "body": message, "m": member})
            connection.execute(text("""
                UPDATE handoff_tickets SET status = 'assigned', record_version = record_version + 1,
                    assigned_membership_id = COALESCE(assigned_membership_id, :m),
                    first_reply_at = COALESCE(first_reply_at, CURRENT_TIMESTAMP)
                WHERE tenant_id = :t AND id = :id
            """), {"t": tenant, "id": ticket["id"], "m": member})
            if ticket["first_reply_at"] is None:
                lead_id = connection.execute(text("SELECT lead_id FROM widget_sessions WHERE tenant_id = :t AND id = :s"),
                                             {"t": tenant, "s": ticket["session_id"]}).scalar_one()
                if lead_id:
                    add_event(connection, tenant, lead_id, "message", f"Replied in the website chat ({ticket_key})",
                              membership_id=member, is_contact=True)
        self._run(authority, Permission.INBOX_REPLY, work)

    def assign_to_me(self, authority: TenantAuthority, ticket_key: str, correlation_id: str) -> None:
        def work(connection, tenant):
            ticket = _open_ticket(connection, tenant, ticket_key)
            connection.execute(text("""
                UPDATE handoff_tickets SET status = 'assigned', assigned_membership_id = :m,
                    record_version = record_version + 1 WHERE tenant_id = :t AND id = :id
            """), {"t": tenant, "id": ticket["id"], "m": UUID(authority.membership_id)})
            _audit(connection, authority, "handoff.assigned", ticket_key, correlation_id, "handoff")
        self._run(authority, Permission.INBOX_REPLY, work)

    def resolve(self, authority: TenantAuthority, ticket_key: str, correlation_id: str) -> None:
        """Close the ticket. The AI answers this chat again from the next message."""
        def work(connection, tenant):
            ticket = _open_ticket(connection, tenant, ticket_key)
            connection.execute(text("""
                UPDATE handoff_tickets SET status = 'resolved', resolved_at = CURRENT_TIMESTAMP,
                    record_version = record_version + 1 WHERE tenant_id = :t AND id = :id
            """), {"t": tenant, "id": ticket["id"]})
            _audit(connection, authority, "handoff.resolved", ticket_key, correlation_id, "handoff")
        self._run(authority, Permission.INBOX_REPLY, work)


def _open_ticket(connection: Connection, tenant: UUID, ticket_key: str):
    row = connection.execute(text("SELECT id, session_id, status, first_reply_at FROM handoff_tickets "
                                  "WHERE tenant_id = :t AND ticket_key = :k FOR UPDATE"),
                             {"t": tenant, "k": ticket_key}).mappings().one_or_none()
    if row is None:
        raise LookupError(ticket_key)
    if row["status"] == "resolved":
        raise InboxRejected("This chat is already resolved. It opens again if the visitor asks for a person.")
    return row
