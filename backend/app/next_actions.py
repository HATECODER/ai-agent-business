"""Who to follow up with today, and why.

Fixed rules on database facts choose and order the list; no model is involved. The owner
sends every message: this module only suggests, and files message drafts for approval.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, granted_permissions, require_permission
from backend.app.business_date import shop_today
from backend.app.database import tenant_transaction
from backend.app.inbox import REASONS, SLOW_REPLY_HOURS
from backend.app.leads import HOT, OPEN_STATUSES, _audit, _shop_date, read_leads

Rule = Literal["quote_expiring", "quote_unanswered", "open_handoff", "follow_up_due", "hot_lead_idle", "reorder_due"]
MAX_ACTIONS = 10
QUOTE_WAIT_DAYS = 3
QUOTE_EXPIRY_DAYS = 2
IDLE_DAYS = 5
RECONTACT_DAYS = 3  # a reorder reminder stays away this long after any contact
MIN_REORDER_GAP_DAYS = 7
DISMISS_DAYS = 3
SUBJECT_KEY = r"^[A-Za-z0-9_-]{3,120}$"
# Order breaks ties between rules of one priority for the same person.
RULE_PRIORITY: dict[Rule, int] = {"open_handoff": 1, "quote_expiring": 1, "quote_unanswered": 1,
                                  "follow_up_due": 2, "hot_lead_idle": 2, "reorder_due": 3}


class NextActionsUnavailable(RuntimeError):
    """The facts could not be read, or a dismissal could not be saved."""


@dataclass(frozen=True)
class LeadFacts:
    key: str
    name: str
    status: str
    score: int
    created_on: date
    last_contact_on: date | None = None
    follow_up_on: date | None = None
    interest: str = ""
    order_days: tuple[date, ...] = ()  # days with a confirmed or delivered order, oldest first


@dataclass(frozen=True)
class QuoteFacts:
    key: str
    subject: str  # the lead key, or the customer key when there is no lead
    name: str
    sent_on: date
    valid_until: date
    total_bdt: str


@dataclass(frozen=True)
class TicketFacts:
    key: str
    subject: str  # the lead key, or the ticket key when the visitor left no details
    name: str
    reason: str
    waiting_minutes: int  # without a first reply


class NextAction(BaseModel):
    subject_key: str
    lead_key: str | None
    name: str
    rule: Rule
    priority: int
    reason: str
    score: int | None
    ticket_key: str | None = None
    quote_key: str | None = None
    interest: str = ""
    drafted_today: bool = False


class NextActionList(BaseModel):
    actions: list[NextAction]
    hidden: int  # further actions beyond the daily limit


def _days(count: int) -> str:
    return f"{count} day{'' if count == 1 else 's'}"


def usual_gap(order_days: Iterable[date]) -> int | None:
    """Average days between a customer's orders; None with fewer than two order days."""
    days = sorted(set(order_days))
    if len(days) < 2:
        return None
    return max(MIN_REORDER_GAP_DAYS, round((days[-1] - days[0]).days / (len(days) - 1)))


def rank_actions(leads: list[LeadFacts], quotes: list[QuoteFacts], tickets: list[TicketFacts], *, today: date,
                 order_day: date, dismissed: dict[str, int] | None = None,
                 drafted: frozenset[str] = frozenset(), people: dict[str, str] | None = None) -> NextActionList:
    """One action per person: the most urgent reason. ``dismissed`` maps a subject key to the priority
    it was put off at, so something more urgent still appears. ``people`` maps a lead key to its
    customer key: a lead and a customer who are the same person share one action, draft and "Not today".
    ``order_day`` is the business date, which orders are recorded with; all else goes by the real date."""
    by_key = {lead.key: lead for lead in leads}

    def person(subject: str) -> str:
        return (people or {}).get(subject, subject)
    found: list[NextAction] = []

    def add(rule: Rule, subject: str, name: str, reason: str, **extra) -> None:
        lead = by_key.get(subject)
        found.append(NextAction(subject_key=subject, lead_key=lead.key if lead else None, name=name, rule=rule,
                                priority=RULE_PRIORITY[rule], reason=reason, score=lead.score if lead else None,
                                interest=lead.interest if lead else "",
                                drafted_today=person(subject) in drafted, **extra))

    for quote in quotes:
        lead = by_key.get(quote.subject)
        if (lead and lead.status not in OPEN_STATUSES) or quote.valid_until < today:
            continue
        contact = lead.last_contact_on if lead else None
        left = (quote.valid_until - today).days
        waited = (today - max(quote.sent_on, contact or quote.sent_on)).days
        text_ = f"Quotation {quote.key} (৳{quote.total_bdt})"
        if left <= QUOTE_EXPIRY_DAYS and contact != today:
            when = "today" if left == 0 else f"in {_days(left)}"
            add("quote_expiring", quote.subject, quote.name, f"{text_} ends {when} and is not accepted yet.",
                quote_key=quote.key)
        elif waited >= QUOTE_WAIT_DAYS:
            add("quote_unanswered", quote.subject, quote.name, f"{text_}: no answer for {_days(waited)}.",
                quote_key=quote.key)
    for ticket in tickets:
        lead = by_key.get(ticket.subject)
        if (lead and lead.status not in OPEN_STATUSES) or ticket.waiting_minutes < SLOW_REPLY_HOURS * 60:
            continue
        add("open_handoff", ticket.subject, ticket.name,
            f"{REASONS[ticket.reason]} in the website chat; no reply for {ticket.waiting_minutes // 60} hours.",
            ticket_key=ticket.key)
    for lead in leads:
        contact = lead.last_contact_on
        if lead.status in OPEN_STATUSES:
            if lead.follow_up_on and lead.follow_up_on <= today and not (contact and contact >= lead.follow_up_on):
                late = (today - lead.follow_up_on).days
                add("follow_up_due", lead.key, lead.name,
                    "Follow-up planned for today." if late == 0 else f"Follow-up was planned {_days(late)} ago.")
            idle = (today - (contact or lead.created_on)).days
            if lead.score >= HOT and idle >= IDLE_DAYS:
                add("hot_lead_idle", lead.key, lead.name, f"Hot lead (score {lead.score}); no contact for {_days(idle)}.")
        elif lead.status == "won":
            gap = usual_gap(lead.order_days)
            since = (order_day - max(lead.order_days)).days if gap else 0
            if gap and since > gap and not (contact and (today - contact).days < RECONTACT_DAYS):
                add("reorder_due", lead.key, lead.name,
                    f"Usually orders about every {_days(gap)}; the last order was {_days(since)} ago.")

    rules = list(RULE_PRIORITY)
    best: dict[str, NextAction] = {}
    for action in sorted(found, key=lambda a: (a.priority, rules.index(a.rule), a.quote_key or a.ticket_key or "")):
        best.setdefault(person(action.subject_key), action)
    put_off: dict[str, int] = {}
    for subject, priority in (dismissed or {}).items():
        put_off[person(subject)] = min(priority, put_off.get(person(subject), 9))
    due = [a for who, a in best.items() if a.priority < put_off.get(who, 9)]
    due.sort(key=lambda a: (a.priority, -(a.score or 0), a.subject_key))
    return NextActionList(actions=due[:MAX_ACTIONS], hidden=max(0, len(due) - MAX_ACTIONS))


def follow_up_payload(subject_key: str, name: str, message: str) -> dict:
    """A message draft for one person, dated today: the proposal store allows one a day."""
    return {"kind": "follow_up", "title": f"Follow-up: {name}"[:200], "body": message,
            "follow_up_for": subject_key, "follow_up_on": shop_today().isoformat()}


def follow_up_message(action: NextAction, shop_name: str) -> str:
    """A plain starting text. Its only facts are the ones the rule used."""
    hello = f"Assalamu alaikum {action.name}! This is {shop_name}."
    about = f" about {action.interest}" if action.interest else ""
    body = {
        "quote_expiring": f"Your quotation {action.quote_key} is ending soon. Would you like to confirm it, or do you have a question?",
        "quote_unanswered": f"Did you get a chance to see your quotation {action.quote_key}? We are happy to answer any question.",
        "follow_up_due": f"We are getting back to you{about}, as we promised. How can we help?",
        "hot_lead_idle": f"You asked us{about or ' about our products'}. Are you still interested? We are happy to help.",
        "reorder_due": "It has been a while since your last order. Would you like the same again, or something new?",
    }
    return f"{hello} {body[action.rule]} Thank you!"


_QUOTES = """
    SELECT q.quote_key, COALESCE(l.lead_key, c.customer_key) AS subject, q.customer_name, q.sent_at, q.valid_until,
        q.total_minor
    FROM quotations q
    LEFT JOIN leads l ON l.tenant_id = q.tenant_id AND l.id = q.lead_id
    LEFT JOIN customers c ON c.tenant_id = q.tenant_id AND c.id = q.customer_id
    WHERE q.tenant_id = :t AND q.status = 'sent' AND q.sent_at IS NOT NULL AND q.valid_until >= :day
    ORDER BY q.valid_until LIMIT 500
"""
_TICKETS = """
    SELECT h.ticket_key, COALESCE(l.lead_key, h.ticket_key) AS subject,
        COALESCE(l.display_name, 'Website visitor') AS name, h.reason,
        floor(EXTRACT(epoch FROM CURRENT_TIMESTAMP - h.opened_at) / 60)::integer AS waiting
    FROM handoff_tickets h
    JOIN widget_sessions s ON s.tenant_id = h.tenant_id AND s.id = h.session_id
    LEFT JOIN leads l ON l.tenant_id = s.tenant_id AND l.id = s.lead_id
    WHERE h.tenant_id = :t AND h.status <> 'resolved' AND h.first_reply_at IS NULL
    ORDER BY h.opened_at LIMIT 200
"""
_ORDERS = """
    SELECT DISTINCT l.lead_key, o.order_date FROM leads l
    JOIN orders o ON o.tenant_id = l.tenant_id AND o.customer_id = l.customer_id
    WHERE l.tenant_id = :t AND l.status = 'won' AND o.status IN ('confirmed', 'delivered')
    ORDER BY o.order_date
"""
# Also used by the proposal store, so one person gets one draft a day whoever asks. A person is the
# customer a lead belongs to, or the lead itself while it has no customer.
DRAFTED_TODAY = """
    SELECT COALESCE(c.customer_key, p.payload->>'follow_up_for') AS person, p.id, p.status
    FROM action_proposals p
    LEFT JOIN leads l ON l.tenant_id = p.tenant_id AND l.lead_key = p.payload->>'follow_up_for'
    LEFT JOIN customers c ON c.tenant_id = l.tenant_id AND c.id = l.customer_id
    WHERE p.tenant_id = :t AND p.action_type = 'save_draft' AND p.payload->>'follow_up_on' = :day
      AND (p.status = 'succeeded' OR (p.status = 'pending' AND p.expires_at > :now))
"""


def follow_up_person(connection: Connection, tenant: UUID, subject_key: str) -> str:
    return connection.execute(text("""
        SELECT c.customer_key FROM leads l JOIN customers c ON c.tenant_id = l.tenant_id AND c.id = l.customer_id
        WHERE l.tenant_id = :t AND l.lead_key = :k
    """), {"t": tenant, "k": subject_key}).scalar_one_or_none() or subject_key


@dataclass
class DatabaseNextActions:
    engine: Engine

    def list(self, authority: TenantAuthority, order_day: date) -> NextActionList:
        require_permission(authority, Permission.LEADS_READ)
        tenant, today = UUID(authority.tenant_id), shop_today()
        try:
            with tenant_transaction(self.engine, authority) as connection:
                leads = read_leads(connection, authority, today)
                orders: dict[str, list[date]] = {}
                for row in connection.execute(text(_ORDERS), {"t": tenant}).mappings():
                    orders.setdefault(row["lead_key"], []).append(row["order_date"])
                quotes = connection.execute(text(_QUOTES), {"t": tenant, "day": today}).mappings().all()
                tickets = connection.execute(text(_TICKETS), {"t": tenant}).mappings().all() \
                    if Permission.INBOX_READ in granted_permissions(authority) else []
                dismissed = connection.execute(text(
                    "SELECT subject_key, priority FROM follow_up_dismissals "
                    "WHERE tenant_id = :t AND dismissed_until > :day"), {"t": tenant, "day": today}).mappings().all()
                drafted = connection.execute(text(DRAFTED_TODAY), {
                    "t": tenant, "day": today.isoformat(), "now": datetime.now(timezone.utc)}).mappings().all()
        except SQLAlchemyError as error:
            raise NextActionsUnavailable("Follow-ups unavailable.") from error
        return rank_actions(
            [LeadFacts(key=x.lead_key, name=x.name, status=x.status, score=x.score, created_on=_shop_date(x.created_at),
                       last_contact_on=x.last_contact_on, follow_up_on=x.next_follow_up_on, interest=x.interest,
                       order_days=tuple(orders.get(x.lead_key, ()))) for x in leads],
            [QuoteFacts(r["quote_key"], r["subject"], r["customer_name"], _shop_date(r["sent_at"]), r["valid_until"],
                        f"{r['total_minor'] / 100:,.2f}".removesuffix(".00")) for r in quotes],
            [TicketFacts(r["ticket_key"], r["subject"], r["name"], r["reason"], r["waiting"]) for r in tickets],
            today=today, order_day=order_day, dismissed={r["subject_key"]: r["priority"] for r in dismissed},
            drafted=frozenset(r["person"] for r in drafted),
            people={x.lead_key: x.customer_key for x in leads if x.customer_key})

    def find(self, authority: TenantAuthority, subject_key: str, order_day: date) -> NextAction | None:
        return next((a for a in self.list(authority, order_day).actions if a.subject_key == subject_key), None)

    def dismiss(self, authority: TenantAuthority, action: NextAction, reason: str, correlation_id: str) -> date:
        """"Not today": put this person off, unless something more urgent comes up."""
        require_permission(authority, Permission.LEADS_LOG)
        until = shop_today() + timedelta(days=DISMISS_DAYS)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                connection.execute(text("""
                    INSERT INTO follow_up_dismissals (tenant_id, subject_key, priority, dismissed_until, reason, membership_id)
                    VALUES (:t, :s, :p, :until, :reason, :m)
                    ON CONFLICT (tenant_id, subject_key) DO UPDATE SET priority = EXCLUDED.priority,
                        dismissed_until = EXCLUDED.dismissed_until, reason = EXCLUDED.reason,
                        membership_id = EXCLUDED.membership_id, created_at = CURRENT_TIMESTAMP
                """), {"t": UUID(authority.tenant_id), "s": action.subject_key, "p": action.priority, "until": until,
                       "reason": reason, "m": UUID(authority.membership_id)})
                _audit(connection, authority, "follow_up.dismissed", action.subject_key, correlation_id, "follow_up")
        except SQLAlchemyError as error:
            raise NextActionsUnavailable("That could not be saved.") from error
        return until
