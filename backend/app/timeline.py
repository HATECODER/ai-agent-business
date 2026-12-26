"""One date-ordered history for a customer or lead, read from every table that records contact.

Each source contributes the same columns, so adding one means adding one SELECT. A source is
skipped when the caller's role may not read it.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from backend.app.authorization import Permission, TenantAuthority, granted_permissions

PAGE_SIZE = 50

# Columns: at, ref (unique per row, breaks ties), kind, channel, detail, amount_minor.
_SOURCES: tuple[tuple[Permission, str], ...] = (
    (Permission.CUSTOMER_DETAILS_READ, """
        SELECT order_date::timestamp AT TIME ZONE 'Asia/Dhaka' AS at, 'order:' || order_key AS ref,
            'order_' || status AS kind, 'order' AS channel, order_key::text AS detail,
            total_amount_minor AS amount_minor
        FROM orders WHERE tenant_id = :t AND customer_id = :customer"""),
    (Permission.CUSTOMER_DETAILS_READ, """
        SELECT occurred_at, 'interaction:' || interaction_key, kind, channel, summary, NULL::bigint
        FROM customer_interactions WHERE tenant_id = :t AND customer_id = :customer"""),
    (Permission.FINANCE_SUMMARY_READ, """
        SELECT p.paid_on::timestamp AT TIME ZONE 'Asia/Dhaka', 'payment:' || p.payment_key,
            'payment', p.method, 'Payment for ' || o.order_key, p.amount_minor
        FROM payments p JOIN orders o ON o.tenant_id = p.tenant_id AND o.id = p.order_id
        WHERE p.tenant_id = :t AND o.customer_id = :customer"""),
    (Permission.LEADS_READ, """
        SELECT e.occurred_at, 'lead:' || e.id, 'lead_' || e.kind, 'lead', e.detail, NULL::bigint
        FROM lead_events e JOIN leads l ON l.tenant_id = e.tenant_id AND l.id = e.lead_id
        WHERE e.tenant_id = :t AND (l.id = :lead OR l.customer_id = :customer)"""),
    (Permission.INBOX_READ, """
        SELECT h.opened_at, 'handoff:' || h.ticket_key, 'handoff', 'website',
            'Asked for a person in the website chat: ' || replace(h.reason, '_', ' '), NULL::bigint
        FROM handoff_tickets h JOIN widget_sessions s ON s.tenant_id = h.tenant_id AND s.id = h.session_id
        JOIN leads l ON l.tenant_id = s.tenant_id AND l.id = s.lead_id
        WHERE h.tenant_id = :t AND (l.id = :lead OR l.customer_id = :customer)"""),
    (Permission.CAMPAIGNS_READ, """
        SELECT d.created_at, 'draft:' || d.id, 'follow_up_drafted', 'draft', 'Message drafted: ' || d.title, NULL::bigint
        FROM drafts d JOIN leads l ON l.tenant_id = d.tenant_id AND l.id = d.lead_id
        WHERE d.tenant_id = :t AND (l.id = :lead OR l.customer_id = :customer)"""),
    # A quotation made for a lead is already in that lead's events.
    (Permission.LEADS_READ, """
        SELECT created_at, 'quote:' || quote_key, 'quote_' || status, 'quote', 'Quotation ' || quote_key,
            total_minor
        FROM quotations WHERE tenant_id = :t AND customer_id = :customer AND lead_id IS NULL"""),
)


class TimelineEvent(BaseModel):
    at: datetime
    kind: str
    channel: str
    summary: str


class TimelinePage(BaseModel):
    events: list[TimelineEvent] = Field(default_factory=list)
    next_cursor: str | None = None


def _parse_cursor(cursor: str | None) -> tuple[datetime | None, str]:
    if not cursor:
        return None, ""
    at, separator, ref = cursor.partition("~")
    if not separator or len(cursor) > 200:
        raise ValueError("Timeline cursor is invalid.")
    moment = datetime.fromisoformat(at)
    if moment.tzinfo is None:
        raise ValueError("Timeline cursor is invalid.")
    return moment, ref


def read_timeline(connection: Connection, authority: TenantAuthority, *, customer_id: UUID | None = None,
                  lead_id: UUID | None = None, before: str | None = None,
                  limit: int = PAGE_SIZE) -> TimelinePage:
    """Newest first. Raises ValueError for a cursor this function did not produce."""
    at, ref = _parse_cursor(before)
    granted = granted_permissions(authority)
    parts = [sql for permission, sql in _SOURCES if permission in granted]
    if not parts:
        return TimelinePage()
    # Only the fixed SELECTs above are joined; every value is a bound parameter.
    query = ("SELECT * FROM (" + " UNION ALL ".join(parts) +  # nosec B608
             ") AS event (at, ref, kind, channel, detail, amount_minor) "
             "WHERE CAST(:at AS timestamptz) IS NULL OR (at, ref) < (CAST(:at AS timestamptz), :ref) "
             "ORDER BY at DESC, ref DESC LIMIT :n")
    rows = connection.execute(
        text(query),
        {"t": UUID(authority.tenant_id), "customer": customer_id, "lead": lead_id,
         "at": at, "ref": ref, "n": limit + 1},
    ).mappings().all()
    events = [TimelineEvent(at=r["at"], kind=r["kind"], channel=r["channel"], summary=_summary(r))
              for r in rows[:limit]]
    last = rows[limit - 1] if len(rows) > limit else None
    return TimelinePage(events=events,
                        next_cursor=f"{last['at'].isoformat()}~{last['ref']}" if last else None)


def _summary(row) -> str:
    if row["amount_minor"] is None:
        return row["detail"]
    return f"{row['detail']}: BDT {int(row['amount_minor']) // 100:,}"
