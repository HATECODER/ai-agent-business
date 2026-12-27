"""Agent tools: thin, permission-checked wrappers over deterministic readers.

Every business number an agent states must come from one of these tools. The
model only chooses which tool to call and explains the result in the user's
language. Write tools never write: they create a pending proposal that a
member must approve.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from pydantic import ValidationError

from backend.app.ai.amounts import unsupported_numbers
from backend.app.actions import (
    PAYMENT_METHODS,
    STOCK_REASONS,
    Proposal,
    ProposalRejected,
    ProposalStore,
)
from backend.app.authorization import (
    AuthorizationDenied,
    Permission,
    TenantAuthority,
    require_permission,
)
from backend.app.business_date import shop_today
from backend.app.bookings import (
    HOURS_TEXT,
    Appointment,
    Schedule,
    ScheduleReader,
    Service,
    clashes,
    free_slots,
    local_start,
    local_view,
    parse_time,
    within_hours,
)
from backend.app.business_facts import (
    CustomerTimelineReader,
    CustomerValueReader,
    FinanceReader,
    InactiveCustomerReader,
    PeriodReader,
    ProductSalesReader,
    StockHistoryReader,
    TaskReader,
    UnpaidOrderReader,
)
from backend.app.business_profile import BusinessProfile
from backend.app.inbox import REASONS as TICKET_REASONS
from backend.app.inbox import DatabaseInbox
from backend.app.leads import OPEN_STATUSES, DatabaseLeadStore, Lead
from backend.app.next_actions import DatabaseNextActions, follow_up_payload
from backend.app.inventory import InventoryItem, InventoryReader, read_all_inventory
from backend.app.hiring import HiringReader, applicant_facts, opening_summary
from backend.app.performance import TaskHistoryReader, performance_facts
from backend.app.invoices import InvoiceReader, invoice_as_text
from backend.app.money import CashFlowReader, ProfitReader
from backend.app.people import (
    LEAVE_TYPES,
    PEOPLE_PERMISSION,
    OwnPeopleReader,
    PeopleReader,
    PolicyReader,
    attendance_counts,
    leave_balance,
    overlapping,
    upcoming_leave,
)
from backend.app.procurement import SupplierReader, restock_plan
from backend.app.quotations import (
    MAX_VALID_DAYS,
    DatabaseQuotationStore,
    QuotationRejected,
    QuoteRequest,
    taka,
)
from backend.app.workflows import RULES as WORKFLOW_RULES
from backend.app.workflows import WorkflowStore, describe, run_workflows

logger = logging.getLogger(__name__)
MAX_LIST_ROWS = 25


class ToolUnavailable(RuntimeError):
    """A tool's backing service is not configured in this deployment."""


@dataclass
class AgentServices:
    """Deterministic readers and the proposal store available to agent tools."""

    inventory: InventoryReader | None = None
    finance_day: FinanceReader | None = None
    period: PeriodReader | None = None
    unpaid_orders: UnpaidOrderReader | None = None
    inactive_customers: InactiveCustomerReader | None = None
    customer_timeline: CustomerTimelineReader | None = None
    tasks: TaskReader | None = None
    product_sales: ProductSalesReader | None = None
    customer_value: CustomerValueReader | None = None
    stock_history: StockHistoryReader | None = None
    workflows: WorkflowStore | None = None
    suppliers: SupplierReader | None = None
    schedule: ScheduleReader | None = None
    cash_flow: CashFlowReader | None = None
    profit: ProfitReader | None = None
    invoices: InvoiceReader | None = None
    people: PeopleReader | None = None
    own_people: OwnPeopleReader | None = None
    hr_policy: PolicyReader | None = None
    hiring: HiringReader | None = None
    task_history: TaskHistoryReader | None = None
    leads: DatabaseLeadStore | None = None
    quotations: DatabaseQuotationStore | None = None
    inbox: DatabaseInbox | None = None
    next_actions: DatabaseNextActions | None = None
    proposals: ProposalStore | None = None
    profile: Callable[[TenantAuthority], BusinessProfile | None] | None = None


@dataclass
class ToolContext:
    authority: TenantAuthority
    agent_id: str
    reference_date: date
    services: AgentServices
    proposals: list[Proposal] = field(default_factory=list)
    # What the model was shown this turn, for checking the numbers in its answer.
    tool_outputs: list[str] = field(default_factory=list)

    def need(self, name: str):
        value = getattr(self.services, name)
        if value is None:
            raise ToolUnavailable(name)
        return value


@dataclass(frozen=True)
class ToolResult:
    data: dict[str, Any]
    source: str


@dataclass(frozen=True)
class AgentTool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[ToolContext, dict[str, Any]], ToolResult]
    writes_proposal: bool = False

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def _params(properties: dict[str, Any] | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": properties or {}, "required": required or []}


def _all_inventory(ctx: ToolContext) -> list[InventoryItem]:
    require_permission(ctx.authority, Permission.INVENTORY_READ)
    return read_all_inventory(ctx.need("inventory"), ctx.authority)


def _stock_row(item: InventoryItem) -> dict[str, Any]:
    return {
        "sku": item.sku,
        "product": item.product_name,
        "variant": item.variant_name,
        "location": item.location_name,
        "quantity": item.quantity,
        "low_stock_threshold": item.low_stock_threshold,
        "price_bdt": (item.base_price_minor // 100) if item.base_price_minor is not None else None,
    }


def _low_stock(ctx: ToolContext, _args: dict) -> ToolResult:
    require_permission(ctx.authority, Permission.INVENTORY_READ)
    items = sorted(
        read_all_inventory(ctx.need("inventory"), ctx.authority, low_stock_only=True),
        key=lambda item: (item.quantity, item.sku),
    )
    rows = [
        {**_stock_row(item),
         "suggested_restock_units": max(0, 2 * item.low_stock_threshold - item.quantity)}
        for item in items
    ]
    return ToolResult(
        {"rule": "low stock = quantity <= threshold; suggestion = max(0, 2*threshold - quantity)",
         "count": len(rows),
         "out_of_stock_count": sum(1 for row in rows if row["quantity"] == 0),
         "total_suggested_units": sum(row["suggested_restock_units"] for row in rows),
         "items": rows[:MAX_LIST_ROWS]},
        f"Inventory: {len(rows)} low-stock variants",
    )


_STOPWORDS = frozenset({
    "a", "an", "the", "of", "for", "in", "how", "many", "much", "left", "stock", "is", "are",
    "er", "ar", "koyta", "koto", "ache", "ase", "ki", "price", "dam",
})


def _tokens(text: str) -> list[str]:
    cleaned = "".join(ch if ch.isalnum() else " " for ch in text.casefold())
    return [t for t in cleaned.split() if t not in _STOPWORDS]


def _match_score(item: InventoryItem, tokens: list[str]) -> int:
    haystack = f"{item.product_name} {item.variant_name} {item.sku}".casefold()
    words = set(_tokens(haystack)) | {haystack.replace("-", "")}
    score = 0
    for token in tokens:
        if token in words or any(w.startswith(token) for w in words if len(token) > 1):
            score += 2
        elif token.rstrip("s") in haystack or token.replace("-", "") in haystack.replace("-", ""):
            score += 1
    return score


def _inventory_lookup(ctx: ToolContext, args: dict) -> ToolResult:
    query = str(args.get("query", "")).strip()
    tokens = _tokens(query)
    items = _all_inventory(ctx)
    if not tokens:
        matches = items
    else:
        scored = [(_match_score(item, tokens), item) for item in items]
        best = max((score for score, _ in scored), default=0)
        # Prefer variants matching every word; otherwise the best partial matches.
        threshold = 2 * len(tokens) if any(score >= 2 * len(tokens) for score, _ in scored) else best
        matches = [item for score, item in scored if score > 0 and score >= threshold]
    return ToolResult(
        {"query": query, "count": len(matches),
         "note": "count=0 means no product matched the search words; it does NOT mean out of stock.",
         "items": [_stock_row(i) for i in matches[:MAX_LIST_ROWS]]},
        f"Inventory lookup: {len(matches)} matching variants",
    )


def _catalog_overview(ctx: ToolContext, _args: dict) -> ToolResult:
    require_permission(ctx.authority, Permission.PRODUCTS_READ)
    products: dict[str, dict[str, Any]] = {}
    for item in _all_inventory(ctx):
        entry = products.setdefault(item.product_name, {
            "product": item.product_name, "variants": [], "total_units": 0, "prices_bdt": set(),
        })
        entry["variants"].append(item.variant_name)
        entry["total_units"] += item.quantity
        if item.base_price_minor is not None:
            entry["prices_bdt"].add(item.base_price_minor // 100)
    rows = [
        {**entry, "prices_bdt": sorted(entry["prices_bdt"])}
        for entry in sorted(products.values(), key=lambda e: e["product"])
    ]
    return ToolResult({"product_count": len(rows), "products": rows[:MAX_LIST_ROWS]},
                      f"Catalog: {len(rows)} products")


def _task_row(task, today: date) -> dict:
    row = task.model_dump(mode="json")
    if task.due_date is not None:
        days = (task.due_date - today).days
        row["due"] = ("overdue by %d day(s)" % -days if days < 0 else
                      "due today" if days == 0 else "due in %d day(s)" % days)
    else:
        row["due"] = "no due date"
    if not task.assignee:
        row["assignee"] = "unassigned"
    return row


def _due_rank(task, today: date) -> int:
    if task.due_date is None:
        return 2
    return 0 if task.due_date <= today else 1


def _pending_tasks(ctx: ToolContext, args: dict) -> ToolResult:
    tasks = ctx.need("tasks")(ctx.authority).tasks
    who = " ".join(str(args.get("assignee") or "").split()).casefold()
    if who:
        tasks = [t for t in tasks if t.assignee and who in t.assignee.casefold()]
    today = ctx.reference_date
    # Overdue and due-today first; the reader's priority order is kept inside each group.
    tasks = sorted(tasks, key=lambda t: _due_rank(t, today))
    overdue = sum(1 for t in tasks if t.due_date and t.due_date < today)
    due_today = sum(1 for t in tasks if t.due_date == today)
    unassigned = sum(1 for t in tasks if not t.assignee)
    label = f"Tasks: {len(tasks)} open" + (f" for {args.get('assignee')}" if who else "")
    return ToolResult(
        {"today": today.isoformat(), "count": len(tasks), "overdue": overdue,
         "due_today": due_today, "unassigned": unassigned,
         "tasks": [_task_row(t, today) for t in tasks[:MAX_LIST_ROWS]]},
        label + (f", {overdue} overdue" if overdue else ""),
    )


def _finance_today(ctx: ToolContext, _args: dict) -> ToolResult:
    facts = ctx.need("finance_day")(ctx.authority, ctx.reference_date)
    return ToolResult(
        {**facts.model_dump(mode="json"),
         "limitation": "Order-cohort view of confirmed/delivered orders; not accounting or profit."},
        f"Finance: {ctx.reference_date.isoformat()} summary",
    )


def _period_days(ctx: ToolContext, args: dict) -> ToolResult:
    try:
        days = int(args.get("days", 7))
    except (TypeError, ValueError):
        days = 7
    days = max(1, min(90, days))
    end = ctx.reference_date
    start = end - timedelta(days=days - 1)
    summary = ctx.need("period")(ctx.authority, start, end)
    return ToolResult(
        {**summary.model_dump(mode="json"),
         "limitation": "Receipts are recorded against order dates; opening balance and "
                       "payment-event dates are not modeled, so this is not a full cash-flow statement."},
        f"Period: {start.isoformat()} to {end.isoformat()}",
    )


def _unpaid_orders(ctx: ToolContext, _args: dict) -> ToolResult:
    summary = ctx.need("unpaid_orders")(ctx.authority, ctx.reference_date)
    return ToolResult(
        {"reference_date": summary.reference_date.isoformat(),
         "count": len(summary.orders),
         "total_outstanding_bdt": summary.total_outstanding_bdt,
         "orders": [o.model_dump(mode="json") for o in summary.orders[:MAX_LIST_ROWS]]},
        f"Receivables: {len(summary.orders)} unpaid orders",
    )


def _inactive_customers(ctx: ToolContext, args: dict) -> ToolResult:
    try:
        days = max(7, min(180, int(args.get("days", 30))))
    except (TypeError, ValueError):
        days = 30
    summary = ctx.need("inactive_customers")(ctx.authority, ctx.reference_date, days)
    keys = summary.inactive_customer_keys
    return ToolResult(
        {"inactive_days": days, "count": len(keys), "customer_keys": keys[:MAX_LIST_ROWS]},
        f"Customers: {len(keys)} inactive for {days}+ days",
    )


def _customer_timeline(ctx: ToolContext, args: dict) -> ToolResult:
    key = str(args.get("customer_key", "")).strip()
    timeline = ctx.need("customer_timeline")(ctx.authority, key)
    if timeline is None:
        return ToolResult({"found": False, "customer_key": key}, f"Memory: {key} not found")
    return ToolResult({"found": True, **timeline.model_dump(mode="json")},
                      f"Memory: {timeline.customer_key} timeline")


def _propose(ctx: ToolContext, action_type: str, payload: dict) -> ToolResult:
    try:
        proposal = ctx.need("proposals").propose(ctx.authority, ctx.agent_id, action_type, payload)
    except ProposalRejected as error:
        # Let the model correct its own arguments instead of failing silently.
        return ToolResult({"error": str(error), "fix": _FIELD_HELP[action_type]},
                          f"Proposal: {action_type} rejected")
    ctx.proposals.append(proposal)
    return ToolResult(
        {"proposal_id": str(proposal.id), "status": proposal.status,
         "note": "Pending owner approval. Nothing has been executed, sent or published."},
        f"Proposal: {action_type} pending approval",
    )


def _lead_row(lead: Lead) -> dict[str, Any]:
    """A lead for the model: never the full phone number."""
    return {**lead.model_dump(mode="json", exclude={"phone", "reasons", "record_version", "created_at"}),
            "why_this_score": [f"{r.label}: {r.points:+d}" for r in lead.reasons if r.applied]}


def _lead_pipeline(ctx: ToolContext, args: dict) -> ToolResult:
    status, band = (str(args.get(name) or "").casefold() or None for name in ("status", "band"))
    result = ctx.need("leads").list(ctx.authority, shop_today(), status=status, band=band)
    return ToolResult(
        {"count": len(result.leads), "status_counts": result.status_counts,
         "band_counts": {name: sum(1 for lead in result.leads if lead.band == name)
                         for name in ("hot", "warm", "cold")},
         "leads": [_lead_row(lead) for lead in result.leads[:MAX_LIST_ROWS]],
         **({"note": "Only the most recently changed leads were read."} if result.truncated else {})},
        f"Leads: {len(result.leads)}" + (f" {band}" if band else "") + (f" {status}" if status else ""))


def _lead_detail(ctx: ToolContext, args: dict) -> ToolResult:
    key = str(args.get("lead_key", "")).strip()[:40]
    found = ctx.need("leads").detail(ctx.authority, key, shop_today())
    if found is None:
        return ToolResult({"found": False, "lead_key": key}, f"Lead: {key} not found")
    return ToolResult({"found": True, **_lead_row(found.lead),
                       "history": [e.model_dump(mode="json") for e in found.timeline.events[:10]]},
                      f"Lead: {found.lead.lead_key}")


def _open_tickets(ctx: ToolContext, _args: dict) -> ToolResult:
    """Who is waiting for a person. The visitors' own words stay in the inbox: they are untrusted text."""
    view = ctx.need("inbox").view(ctx.authority)
    waiting = [t for t in view.tickets if t.status != "resolved"]
    return ToolResult(
        {"open_count": view.open_count, "median_first_reply_minutes": view.median_first_reply_minutes,
         "tickets": [{"ticket_key": t.ticket_key, "why": TICKET_REASONS[t.reason], "needs_reply": t.needs_reply,
                      "waiting_minutes": t.waiting_minutes, "lead_key": t.lead_key, "customer": t.customer_name,
                      "assigned_to": t.assigned_to} for t in waiting[:MAX_LIST_ROWS]],
         "note": "Replies are written on the Inbox page."},
        f"Website chats waiting for a person: {view.open_count}")


def _next_actions(ctx: ToolContext, _args: dict) -> ToolResult:
    found = ctx.need("next_actions").list(ctx.authority, ctx.reference_date)
    return ToolResult(
        {"count": len(found.actions), "more_not_shown": found.hidden,
         "actions": [a.model_dump(mode="json", exclude={"lead_key"}, exclude_none=True) for a in found.actions],
         "note": "Already in the right order. Website chats are answered on the Inbox page."},
        f"Follow-ups today: {len(found.actions)}")


def _propose_follow_up(ctx: ToolContext, args: dict) -> ToolResult:
    failed = "Proposal: follow-up rejected"
    key, message = str(args.get("person_key", "")).strip()[:120].upper(), str(args.get("message", "")).strip()[:2000]
    action = ctx.need("next_actions").find(ctx.authority, key, ctx.reference_date)
    name = action.name if action else None
    if name is None:
        lead = ctx.need("leads").detail(ctx.authority, key, shop_today())
        name = lead.lead.name if lead and lead.lead.status in OPEN_STATUSES else None
    if name is None:
        return ToolResult({"error": "Use the key of an open lead or of someone on today's follow-up list."}, failed)
    if unsupported_numbers(message, ctx.tool_outputs, ""):
        # The numbers are not repeated here: this text must not make them look confirmed.
        return ToolResult({"error": "The message has a number that no tool returned. Read it with a tool first, or "
                                    "write the message without it. Only the owner can offer a discount."}, failed)
    return _propose(ctx, "save_draft", follow_up_payload(key, name, message))


def _propose_lead_update(ctx: ToolContext, args: dict) -> ToolResult:
    require_permission(ctx.authority, Permission.LEADS_LOG)  # leads.read opens the agent, but only to look
    key = str(args.get("lead_key", "")).strip()[:40]
    found = ctx.need("leads").detail(ctx.authority, key, shop_today())
    if found is None:
        return ToolResult({"error": f"Lead {key} was not found.", "fix": _FIELD_HELP["update_lead"]},
                          "Proposal: update_lead rejected")
    due = _due_date(shop_today(), {"due_in_days": args.get("follow_up_in_days")})
    return _propose(ctx, "update_lead", {
        "lead_key": found.lead.lead_key, "lead_name": found.lead.name,
        "record_version": found.lead.record_version, "status": args.get("status") or None,
        "next_follow_up_on": due.isoformat() if due else None,
        "lost_reason": str(args.get("lost_reason") or "")[:200]})


def _propose_quotation(ctx: ToolContext, args: dict) -> ToolResult:
    """Prices, names and totals come from the server; the model gives products and quantities."""
    failed = "Proposal: draft_quotation rejected"
    if any("discount" in str(name).casefold() or "price" in str(name).casefold() for name in args):
        return ToolResult({"error": "Prices come from the catalog and only the owner can set a discount, on the "
                                    "approval card. Propose again without one."}, failed)
    lines, short = [], []
    for line in args.get("lines") if isinstance(args.get("lines"), list) else []:
        query, quantity = (str(line.get("product", "")), _int_arg(line, "quantity")) if isinstance(line, dict) else ("", None)
        item, candidates = _find_variant(ctx, query)
        if item is None:
            return ToolResult({"error": f"Name exactly one variant (SKU) for '{query}'. Ask which one is meant.",
                               "candidates": [_stock_row(i) for i in candidates[:MAX_LIST_ROWS]]}, failed)
        lines.append({"sku": item.sku, "quantity": quantity})
        if quantity and quantity > item.quantity:
            short.append(f"{item.sku}: {quantity} asked, {item.quantity} in stock at {item.location_name}")
    try:
        request = QuoteRequest(
            lead_key=str(args.get("lead_key") or "").strip() or None,
            customer_key=str(args.get("customer_key") or "").strip() or None, lines=lines,
            note=str(args.get("note") or ""), **({"valid_days": args["valid_days"]} if args.get("valid_days") else {}))
        payload = ctx.need("quotations").prepare(ctx.authority, request)
    except (QuotationRejected, ValidationError) as error:
        reason = str(error) if isinstance(error, QuotationRejected) else "A field is missing or not valid."
        return ToolResult({"error": reason, "fix": _FIELD_HELP["draft_quotation"]}, failed)
    result = _propose(ctx, "draft_quotation", payload)
    if "error" in result.data:
        return result
    return ToolResult({**result.data, "customer": payload["customer_name"], "valid_until": payload["valid_until"],
                       "lines": [f"{x['product']} x {x['quantity']} @ BDT {taka(x['unit_price_minor'])}"
                                 for x in payload["lines"]],
                       "total_bdt": taka(payload["total_minor"]), **({"low_stock_warning": short} if short else {})},
                      result.source)


_FIELD_HELP = {
    "draft_quotation": "lead_key like LD-1A2B3C4D or customer_key like CUST-001; lines [{product, quantity "
                       "1-10000}], each one SKU; valid_days 1-90 or omit for 14. Never a price or discount.",
    "update_lead": "lead_key like LD-1A2B3C4D from lead_pipeline; status one of new, contacted, "
                   "qualified, quoted, won, lost; lost needs lost_reason; follow_up_in_days 0-90 "
                   "(not for won or lost). Give at least a status or follow_up_in_days.",
    "create_task": "title 3-200 chars; category one of operations, growth, finance, general; "
                   "priority one of critical, high, medium, low; assignee 2-80 chars or omit; "
                   "due_in_days 0-90 or omit.",
    "draft_purchase_order": "supplier_key like SUP-001 from supplier_overview; lines optional "
                            "[{sku, quantity 1-10000}] using that supplier's SKUs; omit lines "
                            "to use the low-stock plan.",
    "set_workflow_rule": "rule_type one of low_stock_task, daily_follow_ups, unpaid_reminder (value = minimum "
                         "unpaid days 0-90), inactive_winback (value = inactive days 7-180); "
                         "enabled true or false.",
    "adjust_stock": "product is a SKU like BP-KUR-BLU-M; reason one of restock_received, "
                    "customer_return, damaged, lost, count_correction; quantity_change is "
                    "+added/-removed units, or counted_quantity for a physical count.",
    "update_task": "task_key must be an open task from pending_tasks; change one of complete, "
                   "start, reassign (needs assignee), reschedule (needs due_in_days 0-90). "
                   "complete/start take no assignee or due date.",
    "book_appointment": "service is a service_key like SVC-001 or its name; customer is a "
                        "customer_key like CUST-001 or the customer's name; day_offset 0-60 "
                        "(0 = today); time like 15:30 inside shop hours 10:00-20:00.",
    "change_appointment": "appointment_key like APT-001 from appointment_schedule; change one of "
                          "reschedule (needs day_offset and time) or cancel (no time).",
    "record_payment": "order_key like ORD-002 from unpaid_orders; method one of cash, bkash, "
                      "nagad, card, bank, other; amount_bdt whole taka up to the amount still "
                      "owed (omit for the full amount); paid_days_ago 0-30 (0 = today).",
    "request_leave": "leave_type one of annual, sick, unpaid; start_in_days 0-90 (0 = today); "
                     "days 1-30; employee_key like EMP-001 from staff_overview (managers only; "
                     "staff request for themselves).",
    "save_draft": "kind one of campaign, content, social_post, seo, ad, workflow, message, "
                  "job_post; "
                  "title 3-200 chars; body 10-8000 chars.",
}
_CATEGORIES = {"operations", "growth", "finance", "general"}
_PRIORITIES = {"critical", "high", "medium", "low"}


def _propose_task(ctx: ToolContext, args: dict) -> ToolResult:
    category = str(args.get("category", "general")).casefold()
    priority = str(args.get("priority", "medium")).casefold()
    args = {**args,
            "category": category if category in _CATEGORIES else "general",
            "priority": priority if priority in _PRIORITIES else "medium"}
    payload = {
        "title": str(args.get("title", ""))[:200],
        "category": args.get("category", "general"),
        "priority": args.get("priority", "medium"),
    }
    if args.get("assignee"):
        payload["assignee"] = str(args["assignee"])[:80]
    due = _due_date(ctx.reference_date, args)
    if due is not None:
        payload["due_date"] = due.isoformat()
    return _propose(ctx, "create_task", payload)


def _due_date(today: date, args: dict) -> date | None:
    """Due dates come from the server's date plus a day count, never model math."""
    if args.get("due_in_days") is None:
        return None
    try:
        days = int(args["due_in_days"])
    except (TypeError, ValueError):
        return None
    return today + timedelta(days=max(0, min(90, days)))


_CHANGES = {"complete", "start", "reassign", "reschedule"}


def _find_variant(ctx: ToolContext, query: str) -> tuple[InventoryItem | None, list[InventoryItem]]:
    """One exact SKU, or the single best product match; otherwise the candidates."""
    items = _all_inventory(ctx)
    exact = [i for i in items if i.sku.casefold() == query.strip().casefold()]
    if len(exact) == 1:
        return exact[0], exact
    tokens = _tokens(query)
    if not tokens:
        return None, []
    scored = [(_match_score(item, tokens), item) for item in items]
    full = [item for score, item in scored if score >= 2 * len(tokens)]
    if len(full) == 1:
        return full[0], full
    best = max((score for score, _ in scored), default=0)
    return None, full or [item for score, item in scored if best and score == best]


def _int_arg(args: dict, name: str) -> int | None:
    value = args.get(name)
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _propose_stock_adjustment(ctx: ToolContext, args: dict) -> ToolResult:
    reason = str(args.get("reason", "")).casefold()
    if reason not in STOCK_REASONS:
        return ToolResult({"error": "Unknown reason.", "fix": _FIELD_HELP["adjust_stock"]},
                          "Proposal: adjust_stock rejected")
    item, candidates = _find_variant(ctx, str(args.get("product", "")))
    if item is None:
        return ToolResult(
            {"error": "Name exactly one variant (SKU) to adjust.",
             "candidates": [_stock_row(i) for i in candidates[:MAX_LIST_ROWS]]},
            "Proposal: adjust_stock needs one SKU",
        )
    change, counted = _int_arg(args, "quantity_change"), _int_arg(args, "counted_quantity")
    if counted is not None and change is None:
        # Server-side arithmetic: a physical count becomes a delta from the current stock.
        change = counted - item.quantity
        if change == 0:
            return ToolResult({"sku": item.sku, "quantity": item.quantity,
                               "note": "The count matches the recorded stock; no change needed."},
                              f"Stock: {item.sku} already {item.quantity}")
    if change is None:
        return ToolResult({"error": "Give quantity_change or counted_quantity.",
                           "fix": _FIELD_HELP["adjust_stock"]}, "Proposal: adjust_stock rejected")
    if reason in ("damaged", "lost") and change > 0:
        change = -change  # "5 damaged" means remove 5
    payload = {
        "inventory_id": str(item.inventory_id), "sku": item.sku, "location": item.location_name,
        "quantity_before": item.quantity, "quantity_change": change, "reason": reason,
        "note": str(args.get("note") or "")[:160],
    }
    result = _propose(ctx, "adjust_stock", payload)
    if "proposal_id" in result.data:
        result.data.update({"sku": item.sku, "quantity_before": item.quantity,
                            "quantity_after_if_approved": item.quantity + change})
    return result


def _list_workflow_rules(ctx: ToolContext, _args: dict) -> ToolResult:
    rules = ctx.need("workflows").list(ctx.authority)
    on = sum(r.enabled for r in rules)
    return ToolResult({"rules": [describe(r) for r in rules],
                       "note": "Rules run only on Run now (Workflows page or run_workflow_rules); "
                               "results are proposals awaiting approval."},
                      f"Workflows: {on} of {len(rules)} rules on")


def _propose_workflow_rule(ctx: ToolContext, args: dict) -> ToolResult:
    rule_type = str(args.get("rule_type", ""))
    template = WORKFLOW_RULES.get(rule_type)
    if template is None:
        return ToolResult({"error": "Unknown rule.", "fix": _FIELD_HELP["set_workflow_rule"]},
                          "Proposal: set_workflow_rule rejected")
    params = {}
    value = _int_arg(args, "value")
    if template.param is not None and value is not None:
        params[template.param.name] = value
    return _propose(ctx, "set_workflow_rule", {
        "rule_type": rule_type, "enabled": bool(args.get("enabled", True)), "params": params})


def _run_workflow_rules(ctx: ToolContext, _args: dict) -> ToolResult:
    store = ctx.need("workflows")
    rules = store.list(ctx.authority)
    if not any(r.enabled for r in rules):
        return ToolResult({"note": "No rules are switched on. Offer to propose turning one on.",
                           "rules": [describe(r) for r in rules]}, "Workflows: none on")
    run = run_workflows(ctx.authority, ctx.services, ctx.reference_date, rules)
    try:
        store.record_run(ctx.authority, run.summaries)
    except Exception:  # noqa: BLE001 - the run itself succeeded; history is best effort
        logger.warning("Workflow run history could not be saved.")
    ctx.proposals.extend(run.proposals)
    return ToolResult(
        {"results": [r.model_dump() for r in run.results], "proposals_created": len(run.proposals),
         "note": "Each result is a proposal waiting for approval. Nothing was executed or sent."},
        f"Workflows: {len(run.proposals)} proposals from {len(run.results)} rules",
    )


def _bdt(minor: int) -> int:
    return minor // 100


def _supplier_overview(ctx: ToolContext, _args: dict) -> ToolResult:
    suppliers = ctx.need("suppliers")(ctx.authority)
    return ToolResult(
        {"count": len(suppliers), "suppliers": [
            {"supplier_key": s.supplier_key, "name": s.name, "phone": s.phone,
             "lead_time_days": s.lead_time_days, "payment_terms": s.payment_terms,
             "products": [{"sku": p.sku, "product": f"{p.product} {p.variant}",
                           "unit_cost_bdt": _bdt(p.unit_cost_minor), "min_order_qty": p.min_order_qty,
                           "preferred": p.preferred, "in_stock": p.quantity}
                          for p in s.products[:MAX_LIST_ROWS]]}
            for s in suppliers[:MAX_LIST_ROWS]]},
        f"Suppliers: {len(suppliers)}",
    )


def _plan_view(plan) -> dict:
    return {"supplier_key": plan.supplier_key, "supplier": plan.supplier,
            "lead_time_days": plan.lead_time_days, "total_bdt": _bdt(plan.total_minor),
            "units": sum(line.order_units for line in plan.lines),
            "lines": [{"sku": line.sku, "product": line.product, "in_stock": line.quantity_now,
                       "suggested_units": line.suggested_units, "order_units": line.order_units,
                       "unit_cost_bdt": _bdt(line.unit_cost_minor),
                       "line_total_bdt": _bdt(line.line_total_minor)} for line in plan.lines]}


def _restock_by_supplier(ctx: ToolContext, _args: dict) -> ToolResult:
    plans, missing = restock_plan(ctx.need("suppliers")(ctx.authority))
    total = sum(plan.total_minor for plan in plans)
    return ToolResult(
        {"rule": "order_units = max(suggested restock, supplier minimum order); "
                 "suggested = max(0, 2*threshold - quantity)",
         "supplier_count": len(plans), "grand_total_bdt": _bdt(total),
         "plans": [_plan_view(plan) for plan in plans],
         "low_stock_without_supplier": missing},
        f"Restock plan: {len(plans)} suppliers, BDT {_bdt(total):,}",
    )


def _propose_purchase_order(ctx: ToolContext, args: dict) -> ToolResult:
    key = str(args.get("supplier_key", "")).strip().upper()
    suppliers = {s.supplier_key.upper(): s for s in ctx.need("suppliers")(ctx.authority)}
    supplier = suppliers.get(key)
    if supplier is None:
        return ToolResult({"error": f"{key or 'That supplier'} is not a supplier.",
                           "supplier_keys": sorted(suppliers)}, "Proposal: draft_purchase_order rejected")
    costs = {p.sku.upper(): p for p in supplier.products}
    requested = args.get("lines") or []
    if requested:
        lines = []
        for item in requested[:30]:
            sku = str((item or {}).get("sku", "")).strip().upper()
            product = costs.get(sku)
            quantity = _int_arg(item or {}, "quantity")
            if product is None or quantity is None:
                return ToolResult(
                    {"error": f"{sku or 'A line'} needs a SKU this supplier sells and a quantity.",
                     "supplier_skus": sorted(costs)}, "Proposal: draft_purchase_order rejected")
            lines.append({"sku": product.sku, "quantity": quantity,
                          "unit_cost_minor": product.unit_cost_minor})
    else:
        plan = next((p for p in restock_plan([supplier])[0]), None)
        if plan is None:
            return ToolResult({"note": f"Nothing from {supplier.name} is low on stock. "
                                       "Give lines to order anyway."},
                              f"Restock plan: nothing low for {supplier.supplier_key}")
        lines = [{"sku": line.sku, "quantity": line.order_units,
                  "unit_cost_minor": line.unit_cost_minor} for line in plan.lines]
    total = sum(line["quantity"] * line["unit_cost_minor"] for line in lines)
    result = _propose(ctx, "draft_purchase_order", {
        "supplier_key": supplier.supplier_key, "supplier_name": supplier.name, "lines": lines,
        "total_minor": total, "note": str(args.get("note") or "")[:200]})
    if "proposal_id" in result.data:
        result.data.update({"supplier": supplier.name, "lines": len(lines),
                            "units": sum(line["quantity"] for line in lines),
                            "total_bdt": _bdt(total)})
    return result


def _stock_history(ctx: ToolContext, args: dict) -> ToolResult:
    item, candidates = _find_variant(ctx, str(args.get("product", "")))
    if item is None:
        return ToolResult({"error": "Name exactly one variant (SKU).",
                           "candidates": [i.sku for i in candidates[:MAX_LIST_ROWS]]},
                          "Stock history: needs one SKU")
    moves = ctx.need("stock_history")(ctx.authority, item.sku, 10)
    return ToolResult(
        {"sku": item.sku, "current_quantity": item.quantity, "count": len(moves),
         "movements": [m.model_dump(mode="json") for m in moves],
         "note": "Only changes recorded in BizPilot appear here; imported snapshots are not "
                 "movements."},
        f"Stock history: {item.sku}, {len(moves)} movements",
    )


def _propose_task_update(ctx: ToolContext, args: dict) -> ToolResult:
    key = str(args.get("task_key", "")).strip().upper()
    change = str(args.get("change", "")).casefold()
    if change not in _CHANGES:
        return ToolResult({"error": "Unknown change.", "fix": _FIELD_HELP["update_task"]},
                          "Proposal: update_task rejected")
    open_tasks = {t.task_key.upper(): t for t in ctx.need("tasks")(ctx.authority).tasks}
    task = open_tasks.get(key)
    if task is None:
        return ToolResult(
            {"error": f"{key or 'That task'} is not an open task.",
             "open_task_keys": sorted(open_tasks)[:MAX_LIST_ROWS]},
            "Proposal: update_task rejected",
        )
    payload: dict[str, Any] = {"task_key": task.task_key, "change": change,
                               "task_title": task.title}
    if change == "reassign":
        payload["assignee"] = str(args.get("assignee") or "")[:80]
    if change == "reschedule":
        due = _due_date(ctx.reference_date, args)
        payload["due_date"] = due.isoformat() if due else None
    return _propose(ctx, "update_task", payload)


def _propose_draft(ctx: ToolContext, args: dict) -> ToolResult:
    return _propose(ctx, "save_draft", {
        "kind": args.get("kind", "content"),
        "title": str(args.get("title", ""))[:200],
        "body": str(args.get("body", ""))[:8000],
        "channel": args.get("channel") or None,
        "pay_link_order_key": str(args.get("pay_link_order_key") or "").strip()[:120] or None,
    })


def _days(args: dict, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(args.get("days", default))))
    except (TypeError, ValueError):
        return default


def _product_sales(ctx: ToolContext, args: dict) -> ToolResult:
    days = _days(args, 30, 7, 180)
    end = ctx.reference_date
    start = end - timedelta(days=days - 1)
    summary = ctx.need("product_sales")(ctx.authority, start, end)
    data = summary.model_dump(mode="json")
    data["rule"] = ("Best sellers = units from confirmed/delivered orders in the window; "
                    "slow movers = in stock with zero sales in the window.")
    data["sold_out_best_sellers"] = [r["sku"] for r in data["best_sellers"] if r["current_stock"] == 0]
    return ToolResult(
        data,
        f"Product sales: {len(summary.best_sellers)} sellers, {len(summary.slow_movers)} slow movers "
        f"({start.isoformat()} to {end.isoformat()})",
    )


def _customer_segments(ctx: ToolContext, args: dict) -> ToolResult:
    days = _days(args, 90, 7, 365)
    end = ctx.reference_date
    start = end - timedelta(days=days - 1)
    customers = ctx.need("customer_value")(ctx.authority, start, end).customers
    query = str(args.get("product_query", "")).strip()
    tokens = _tokens(query)
    if tokens:
        customers = [
            c for c in customers
            if all(token in " ".join(c.products + c.skus).casefold() for token in tokens)
        ]
    rows = [c.model_dump(mode="json") for c in customers[:MAX_LIST_ROWS]]
    return ToolResult(
        {"window_days": days, "product_query": query or None, "count": len(customers),
         "ranked_by": "confirmed/delivered revenue in the window, highest first",
         "customers": rows},
        f"Segments: {len(customers)} customers"
        + (f" who bought '{query}'" if query else " ranked by value")
        + f" ({days} days)",
    )


# ── bookings ────────────────────────────────────────────────────────────────

MAX_BOOKING_DAYS = 60


def _day(ctx: ToolContext, args: dict) -> date | None:
    """A booking day is the server business date plus an offset, never model date math."""
    offset = _int_arg(args, "day_offset")
    if offset is None or not 0 <= offset <= MAX_BOOKING_DAYS:
        return None
    return ctx.reference_date + timedelta(days=offset)


def _schedule(ctx: ToolContext, start: date, end: date):
    return ctx.need("schedule")(ctx.authority, start, end)


def _service_row(service: Service) -> dict:
    return {"service_key": service.service_key, "name": service.name,
            "duration_minutes": service.duration_minutes,
            "price_bdt": _bdt(service.price_minor)}


def _find_service(services: list[Service], query: str) -> tuple[Service | None, list[Service]]:
    exact = [s for s in services if s.service_key.casefold() == query.strip().casefold()]
    if exact:
        return exact[0], exact
    tokens = _tokens(query)
    matches = [s for s in services if tokens and all(t in s.name.casefold() for t in tokens)]
    if not matches and tokens:
        matches = [s for s in services if any(t in s.name.casefold() for t in tokens)]
    return (matches[0] if len(matches) == 1 else None), matches


def _appointment_schedule(ctx: ToolContext, args: dict) -> ToolResult:
    days = _days(args, 7, 1, 30)
    start = ctx.reference_date
    end = start + timedelta(days=days - 1)
    schedule = _schedule(ctx, start, end)
    booked = [a for a in schedule.appointments if a.status == "booked"]
    by_day: dict[str, int] = {}
    for appointment in booked:
        key = local_view(appointment)["date"]
        by_day[key] = by_day.get(key, 0) + 1
    statuses: dict[str, int] = {}
    for appointment in schedule.appointments:
        statuses[appointment.status] = statuses.get(appointment.status, 0) + 1
    return ToolResult(
        {"today": start.isoformat(), "to": end.isoformat(), "shop_hours": HOURS_TEXT,
         "booked_count": len(booked), "count_by_status": statuses, "booked_by_day": by_day,
         "services": [_service_row(s) for s in schedule.services],
         "appointments": [local_view(a) for a in schedule.appointments[:MAX_LIST_ROWS]]},
        f"Bookings: {len(booked)} booked, {start.isoformat()} to {end.isoformat()}",
    )


def _free_slots(ctx: ToolContext, args: dict) -> ToolResult:
    day = _day(ctx, args)
    if day is None:
        return ToolResult({"error": f"day_offset must be 0-{MAX_BOOKING_DAYS} (0 = today)."},
                          "Free slots: needs a day")
    schedule = _schedule(ctx, day, day)
    service, candidates = _find_service(schedule.services, str(args.get("service", "")))
    if service is None:
        return ToolResult({"error": "Name exactly one service.",
                           "services": [_service_row(s) for s in candidates or schedule.services]},
                          "Free slots: needs one service")
    slots = free_slots(schedule.appointments, day, service.duration_minutes)
    return ToolResult(
        {"date": day.isoformat(), "weekday": day.strftime("%A"), "service": _service_row(service),
         "shop_hours": HOURS_TEXT, "free_count": len(slots), "free_start_times": slots},
        f"Free slots: {len(slots)} for {service.name} on {day.isoformat()}",
    )


def _slot_problem(schedule, day: date, at, minutes: int, ignore: str | None = None) -> dict | None:
    if not within_hours(day, at, minutes):
        return {"error": f"That time does not fit inside shop hours {HOURS_TEXT}."}
    start = local_start(day, at)
    taken = clashes(schedule.appointments, start, start + timedelta(minutes=minutes), ignore)
    if taken:
        return {"error": f"{day.isoformat()} {at.strftime('%H:%M')} is already booked "
                         f"({taken[0].appointment_key}).",
                "free_start_times_that_day": free_slots(schedule.appointments, day, minutes, ignore)}
    return None


def _propose_booking(ctx: ToolContext, args: dict) -> ToolResult:
    day, at = _day(ctx, args), parse_time(str(args.get("time", "")))
    if day is None or at is None:
        return ToolResult({"error": "Give day_offset and time.", "fix": _FIELD_HELP["book_appointment"]},
                          "Proposal: book_appointment rejected")
    schedule = _schedule(ctx, day, day)
    service, candidates = _find_service(schedule.services, str(args.get("service", "")))
    if service is None:
        return ToolResult({"error": "Name exactly one service.",
                           "services": [_service_row(s) for s in candidates or schedule.services]},
                          "Proposal: book_appointment needs one service")
    problem = _slot_problem(schedule, day, at, service.duration_minutes)
    if problem:
        return ToolResult(problem, "Proposal: book_appointment slot not free")
    customer = " ".join(str(args.get("customer", "")).split())[:120]
    is_key = customer.upper().startswith("CUST-")
    payload = {"service_key": service.service_key, "service_name": service.name,
               "customer_key": customer.upper() if is_key else None,
               "customer_name": customer.upper() if is_key else customer,
               "day": day.isoformat(), "start_time": at.strftime("%H:%M"),
               "duration_minutes": service.duration_minutes,
               "note": str(args.get("note") or "")[:200]}
    result = _propose(ctx, "book_appointment", payload)
    if "proposal_id" in result.data:
        end = local_start(day, at) + timedelta(minutes=service.duration_minutes)
        result.data.update({"service": service.name, "date": day.isoformat(),
                            "weekday": day.strftime("%A"), "time": at.strftime("%H:%M"),
                            "end_time": end.strftime("%H:%M")})
    return result


def _find_appointment(ctx: ToolContext, key: str) -> tuple[Appointment | None, Schedule]:
    schedule = _schedule(ctx, ctx.reference_date,
                         ctx.reference_date + timedelta(days=MAX_BOOKING_DAYS))
    found = next((a for a in schedule.appointments if a.appointment_key.upper() == key), None)
    return found, schedule


def _propose_appointment_change(ctx: ToolContext, args: dict) -> ToolResult:
    key = str(args.get("appointment_key", "")).strip().upper()
    change = str(args.get("change", "")).casefold()
    if change not in ("reschedule", "cancel"):
        return ToolResult({"error": "Unknown change.", "fix": _FIELD_HELP["change_appointment"]},
                          "Proposal: change_appointment rejected")
    appointment, schedule = _find_appointment(ctx, key)
    if appointment is None or appointment.status != "booked":
        booked = [a.appointment_key for a in schedule.appointments if a.status == "booked"]
        return ToolResult({"error": f"{key or 'That appointment'} is not an upcoming booked "
                                    "appointment.", "booked_keys": booked[:MAX_LIST_ROWS]},
                          "Proposal: change_appointment rejected")
    minutes = int((appointment.ends_at - appointment.starts_at).total_seconds() // 60)
    payload: dict[str, Any] = {
        "appointment_key": appointment.appointment_key, "change": change,
        "starts_at_before": appointment.starts_at.isoformat(),
        "customer_name": appointment.customer_name, "service_name": appointment.service,
        "duration_minutes": minutes}
    if change == "reschedule":
        day, at = _day(ctx, args), parse_time(str(args.get("time", "")))
        if day is None or at is None:
            return ToolResult({"error": "Reschedule needs day_offset and time.",
                               "fix": _FIELD_HELP["change_appointment"]},
                              "Proposal: change_appointment rejected")
        # _day caps the offset at MAX_BOOKING_DAYS, so `schedule` already covers that day.
        problem = _slot_problem(schedule, day, at, minutes, appointment.appointment_key)
        if problem:
            return ToolResult(problem, "Proposal: change_appointment slot not free")
        payload.update({"day": day.isoformat(), "start_time": at.strftime("%H:%M")})
    result = _propose(ctx, "change_appointment", payload)
    if "proposal_id" in result.data:
        result.data.update({"was": local_view(appointment)})
    return result


def _appointment_reminders(ctx: ToolContext, args: dict) -> ToolResult:
    days = _days(args, 1, 1, 7)
    start = ctx.reference_date + timedelta(days=1)
    end = ctx.reference_date + timedelta(days=days)
    booked = [a for a in _schedule(ctx, start, end).appointments if a.status == "booked"]
    return ToolResult(
        {"from": start.isoformat(), "to": end.isoformat(), "count": len(booked),
         "appointments": [local_view(a) for a in booked[:MAX_LIST_ROWS]],
         "note": "To prepare reminders, call propose_draft kind=message with one short "
                 "message per appointment (name, service, date, time). BizPilot never sends "
                 "them; the owner copies and sends."},
        f"Reminders: {len(booked)} appointments {start.isoformat()} to {end.isoformat()}",
    )


# ── cash flow and profit ────────────────────────────────────────────────────

def _window(ctx: ToolContext, args: dict, default: int) -> tuple[date, date]:
    days = _days(args, default, 1, 90)
    return ctx.reference_date - timedelta(days=days - 1), ctx.reference_date


def _cash_flow(ctx: ToolContext, args: dict) -> ToolResult:
    start, end = _window(ctx, args, 7)
    summary = ctx.need("cash_flow")(ctx.authority, start, end)
    data = summary.model_dump(mode="json")
    data["rule"] = ("cash in = payments by the date they were received; cash out = recorded "
                    "expenses by date; net = in - out; receivable = confirmed/delivered orders "
                    "placed by the end date minus payments received for them by then.")
    data["limitation"] = ("No opening cash balance, and supplier purchases count only when "
                          "recorded as expenses.")
    return ToolResult(data, f"Cash flow: in BDT {summary.cash_in_bdt:,}, out BDT "
                            f"{summary.cash_out_bdt:,} ({start.isoformat()} to {end.isoformat()})")


def _profit_summary(ctx: ToolContext, args: dict) -> ToolResult:
    start, end = _window(ctx, args, 30)
    summary = ctx.need("profit")(ctx.authority, start, end)
    data = summary.model_dump(mode="json")
    data["products"] = data["products"][:MAX_LIST_ROWS]
    data["rule"] = ("revenue = confirmed/delivered order lines placed in the window; cost of "
                    "goods = units x current cost price; gross profit = revenue - cost of goods "
                    "(costed lines only); net profit = gross profit - expenses in the window.")
    data["limitation"] = ("Uses today's cost prices, not the cost at the time of sale; an "
                          "estimate, not accounting or tax figures.")
    return ToolResult(data, f"Profit: gross BDT {summary.gross_profit_bdt:,}, net BDT "
                            f"{summary.net_profit_bdt:,} ({start.isoformat()} to {end.isoformat()})")


# ── invoices and recorded payments ──────────────────────────────────────────

def _profile_or_none(ctx: ToolContext):
    loader = ctx.services.profile
    if loader is None:
        return None
    try:
        return loader(ctx.authority)
    except Exception:  # noqa: BLE001 - the profile only adds the shop name
        return None


def _invoice_for_order(ctx: ToolContext, args: dict) -> ToolResult:
    key = str(args.get("order_key", "")).strip().upper()
    invoice = ctx.need("invoices")(ctx.authority, key)
    if invoice is None:
        return ToolResult({"found": False, "order_key": key}, f"Invoice: {key or 'order'} not found")
    data = invoice.model_dump(mode="json")
    data["found"] = True
    data["text"] = invoice_as_text(invoice, _profile_or_none(ctx))
    data["note"] = "BizPilot never sends invoices; the owner prints or copies this text."
    return ToolResult(data, f"Invoice: {invoice.invoice_number}, BDT {invoice.outstanding_bdt:,} due")


def _propose_payment_record(ctx: ToolContext, args: dict) -> ToolResult:
    key = str(args.get("order_key", "")).strip().upper()
    method = str(args.get("method", "")).casefold()
    if method not in PAYMENT_METHODS:
        return ToolResult({"error": "Unknown payment method.", "fix": _FIELD_HELP["record_payment"]},
                          "Proposal: record_payment rejected")
    invoice = ctx.need("invoices")(ctx.authority, key)
    if invoice is None or invoice.status not in ("confirmed", "delivered"):
        return ToolResult({"error": f"{key or 'That order'} is not a confirmed or delivered order."},
                          "Proposal: record_payment rejected")
    if invoice.outstanding_bdt <= 0:
        return ToolResult({"order_key": invoice.order_key, "outstanding_bdt": 0,
                           "note": "This order is already paid in full; nothing to record."},
                          f"Invoice: {invoice.order_key} already paid")
    amount = _int_arg(args, "amount_bdt")
    amount = invoice.outstanding_bdt if amount is None else amount
    if not 0 < amount <= invoice.outstanding_bdt:
        return ToolResult({"error": f"Amount must be between 1 and {invoice.outstanding_bdt:,} BDT "
                                    "(the amount still owed).", "outstanding_bdt": invoice.outstanding_bdt},
                          "Proposal: record_payment rejected")
    days_ago = _int_arg(args, "paid_days_ago") or 0
    if not 0 <= days_ago <= 30:
        return ToolResult({"error": "paid_days_ago must be 0-30.", "fix": _FIELD_HELP["record_payment"]},
                          "Proposal: record_payment rejected")
    paid_on = ctx.reference_date - timedelta(days=days_ago)
    result = _propose(ctx, "record_payment", {
        "order_key": invoice.order_key, "customer_key": invoice.customer_key,
        "amount_minor": amount * 100, "method": method, "paid_on": paid_on.isoformat(),
        "outstanding_before_minor": invoice.outstanding_bdt * 100,
        "note": str(args.get("note") or "")[:160]})
    if "proposal_id" in result.data:
        result.data.update({"order_key": invoice.order_key, "amount_bdt": amount,
                            "paid_on": paid_on.isoformat(),
                            "outstanding_after_if_approved_bdt": invoice.outstanding_bdt - amount,
                            "approval": "Only an owner or admin can approve recording money."})
    return result


# ── people ──────────────────────────────────────────────────────────────────

NOT_LINKED = ("Your login is not linked to an employee record, so I can't show personal "
              "leave. Ask the owner to link it.")


def _year_window(ctx: ToolContext, days: int = 1) -> tuple[date, date]:
    return ctx.reference_date - timedelta(days=days - 1), ctx.reference_date


def _leave_row(record, names: dict[str, str]) -> dict:
    return {**record.model_dump(mode="json"), "name": names.get(record.employee_key, "")}


def _is_manager(ctx: ToolContext) -> bool:
    try:
        require_permission(ctx.authority, PEOPLE_PERMISSION)
    except AuthorizationDenied:
        return False
    return True


def _staff_overview(ctx: ToolContext, _args: dict) -> ToolResult:
    start, end = _year_window(ctx)
    data = ctx.need("people")(ctx.authority, start, end)
    names = {e.employee_key: e.name for e in data.employees}
    today = {r.employee_key: r.status for r in data.attendance if r.work_date == end}
    return ToolResult(
        {"today": end.isoformat(), "count": len(data.employees),
         "employees": [{**e.model_dump(mode="json"),
                        "today_attendance": today.get(e.employee_key, "not recorded"),
                        "leave": leave_balance(e, data.leave, end.year)}
                       for e in data.employees[:MAX_LIST_ROWS]],
         "upcoming_leave": [_leave_row(r, names) for r in upcoming_leave(data.leave, end)][:MAX_LIST_ROWS]},
        f"Staff: {len(data.employees)} employees",
    )


def _attendance_summary(ctx: ToolContext, args: dict) -> ToolResult:
    days = _days(args, 7, 1, 31)
    start, end = _year_window(ctx, days)
    data = ctx.need("people")(ctx.authority, start, end)
    rows = attendance_counts(data.employees, data.attendance)
    return ToolResult(
        {"from": start.isoformat(), "to": end.isoformat(), "employees": rows,
         "rule": "Counts only days with an attendance record; unrecorded days are not absences."},
        f"Attendance: {len(rows)} employees, {start.isoformat()} to {end.isoformat()}",
    )


def _hr_policy(ctx: ToolContext, _args: dict) -> ToolResult:
    policy = ctx.need("hr_policy")(ctx.authority)
    if not policy:
        return ToolResult({"found": False, "note": "No HR policy is saved for this shop."},
                          "HR policy: none saved")
    return ToolResult({"found": True, "policy_text": policy,
                       "rule": "Answer only from this text; if it does not cover the question, "
                               "say so and suggest asking the owner."}, "HR policy")


def _my_leave_balance(ctx: ToolContext, _args: dict) -> ToolResult:
    start, end = _year_window(ctx)
    data = ctx.need("own_people")(ctx.authority, start, end)
    if data is None:
        return ToolResult({"linked": False, "note": NOT_LINKED}, "My leave: login not linked")
    me = data.employees[0]
    names = {me.employee_key: me.name}
    return ToolResult(
        {"linked": True, **leave_balance(me, data.leave, end.year),
         "upcoming_leave": [_leave_row(r, names) for r in upcoming_leave(data.leave, end)]},
        f"My leave: {me.name}",
    )


def _propose_leave_request(ctx: ToolContext, args: dict) -> ToolResult:
    leave_type = str(args.get("leave_type", "")).casefold()
    start_in, days = _int_arg(args, "start_in_days"), _int_arg(args, "days")
    if (leave_type not in LEAVE_TYPES or start_in is None or not 0 <= start_in <= 90
            or days is None or not 1 <= days <= 30):
        return ToolResult({"error": "Give leave_type, start_in_days and days.",
                           "fix": _FIELD_HELP["request_leave"]}, "Proposal: request_leave rejected")
    window = _year_window(ctx)
    if _is_manager(ctx):
        data = ctx.need("people")(ctx.authority, *window)
        wanted = str(args.get("employee_key", "")).strip().casefold()
        matches = [e for e in data.employees
                   if wanted and (e.employee_key.casefold() == wanted or wanted in e.name.casefold())]
        if len(matches) != 1:
            return ToolResult({"error": "Name exactly one employee.",
                               "employees": [{"employee_key": e.employee_key, "name": e.name}
                                             for e in data.employees]},
                              "Proposal: request_leave needs one employee")
        employee = matches[0]
    else:
        data = ctx.need("own_people")(ctx.authority, *window)
        if data is None:
            return ToolResult({"error": NOT_LINKED}, "Proposal: request_leave login not linked")
        employee = data.employees[0]
    start = ctx.reference_date + timedelta(days=start_in)
    end = start + timedelta(days=days - 1)
    clash = overlapping(data.leave, employee.employee_key, start, end)
    if clash:
        return ToolResult({"error": f"{employee.name} already has approved leave "
                                    f"{clash[0].request_key} ({clash[0].start_date} to "
                                    f"{clash[0].end_date})."}, "Proposal: request_leave overlaps")
    balance = leave_balance(employee, data.leave, start.year)
    if leave_type == "annual" and days > balance["annual_remaining"]:
        return ToolResult({"error": f"{employee.name} has {balance['annual_remaining']} annual "
                                    "leave day(s) left.", "balance": balance},
                          "Proposal: request_leave over balance")
    result = _propose(ctx, "request_leave", {
        "employee_key": employee.employee_key, "employee_name": employee.name,
        "leave_type": leave_type, "start_date": start.isoformat(), "end_date": end.isoformat(),
        "days": days, "reason": str(args.get("reason") or "")[:200]})
    if "proposal_id" in result.data:
        result.data.update({"employee": employee.name, "start_date": start.isoformat(),
                            "end_date": end.isoformat(), "days": days,
                            "approval": "An owner or admin approves leave."})
        if leave_type == "annual":
            result.data["annual_remaining_after_if_approved"] = balance["annual_remaining"] - days
    return result


# ── hiring ──────────────────────────────────────────────────────────────────

FACTS_ONLY = ("Facts only, listed in the order people applied. Do not rank, score, compare or "
              "recommend applicants, and do not suggest who to hire or reject; the owner decides.")


def _job_openings(ctx: ToolContext, _args: dict) -> ToolResult:
    data = ctx.need("hiring")(ctx.authority)
    rows = [opening_summary(o, data.applicants, ctx.reference_date) for o in data.openings]
    open_count = sum(1 for o in data.openings if o.status == "open")
    return ToolResult({"today": ctx.reference_date.isoformat(), "open_count": open_count,
                       "openings": rows[:MAX_LIST_ROWS]},
                      f"Hiring: {open_count} open roles")


def _applicant_summary(ctx: ToolContext, args: dict) -> ToolResult:
    data = ctx.need("hiring")(ctx.authority)
    openings = {o.opening_key.upper(): o for o in data.openings}
    key = str(args.get("opening_key", "")).strip().upper()
    if key and key not in openings:
        return ToolResult({"error": f"{key} is not a job opening.", "opening_keys": sorted(openings)},
                          "Applicants: unknown opening")
    # Always application order (never a ranking), whatever order the reader returned.
    chosen = sorted((a for a in data.applicants if not key or a.opening_key.upper() == key),
                    key=lambda a: (a.applied_on, a.applicant_key))
    stage = str(args.get("stage", "")).casefold()
    if stage:
        chosen = [a for a in chosen if a.stage == stage]
    return ToolResult(
        {"opening": opening_summary(openings[key], data.applicants, ctx.reference_date) if key else None,
         "count": len(chosen), "rule": FACTS_ONLY,
         "applicants": [applicant_facts(a, openings.get(a.opening_key.upper()), ctx.reference_date)
                        for a in chosen[:MAX_LIST_ROWS]]},
        f"Applicants: {len(chosen)}" + (f" for {key}" if key else ""),
    )


# ── performance ─────────────────────────────────────────────────────────────

def _staff_performance(ctx: ToolContext, args: dict) -> ToolResult:
    days = _days(args, 30, 7, 90)
    start, end = _year_window(ctx, days)
    people = ctx.need("people")(ctx.authority, start, end)
    tasks = ctx.need("task_history")(ctx.authority, start, end)
    wanted = str(args.get("employee_key", "")).strip().casefold()
    employees = people.employees
    if wanted:
        employees = [e for e in employees
                     if e.employee_key.casefold() == wanted or wanted in e.name.casefold()]
        if len(employees) != 1:
            return ToolResult({"error": "Name exactly one employee.",
                               "employees": [{"employee_key": e.employee_key, "name": e.name}
                                             for e in people.employees]},
                              "Performance: needs one employee")
    facts = performance_facts(employees, tasks, people.attendance, start, end)
    if wanted:
        facts["other_assignees"] = []
    facts["employees"] = facts["employees"][:MAX_LIST_ROWS]
    return ToolResult(facts, f"Performance: {len(facts['employees'])} employees, "
                             f"{start.isoformat()} to {end.isoformat()}")


_LEAD_STATUSES = ["new", "contacted", "qualified", "quoted", "won", "lost"]
_LEAD_KEY = {"type": "string", "description": "Lead key like LD-1A2B3C4D."}

TOOLS: dict[str, AgentTool] = {tool.name: tool for tool in (
    AgentTool("lead_pipeline",
              "List leads with their score, band (hot, warm, cold) and the reasons, best score first.",
              _params({"status": {"type": "string", "enum": _LEAD_STATUSES},
                       "band": {"type": "string", "enum": ["hot", "warm", "cold"]}}), _lead_pipeline),
    AgentTool("lead_detail", "One lead: score with reasons, follow-up date and recent history.",
              _params({"lead_key": _LEAD_KEY}, ["lead_key"]), _lead_detail),
    AgentTool("open_tickets", "Website chats waiting for a person: who, why and for how many minutes.",
              _params(), _open_tickets),
    AgentTool("next_actions", "Who to follow up with today, in order, with the reason for each. Fixed rules choose "
              "them: unanswered or expiring quotations, planned follow-ups, quiet hot leads, waiting chats, reorders.",
              _params(), _next_actions),
    AgentTool("propose_follow_up", "Propose one follow-up message draft for a lead or customer, for owner approval. "
              "The owner sends it. One a day per person.",
              _params({"person_key": {"type": "string", "description": "Lead key like LD-1A2B3C4D or a subject_key from next_actions"},
                       "message": {"type": "string", "description": "The full message, in the customer's language"}},
                      ["person_key", "message"]),
              _propose_follow_up, writes_proposal=True),
    AgentTool("propose_lead_update",
              "Propose a new status or follow-up date for one lead. An owner or admin approves it.",
              _params({"lead_key": _LEAD_KEY, "status": {"type": "string", "enum": _LEAD_STATUSES},
                       "follow_up_in_days": {"type": "integer", "minimum": 0, "maximum": 90},
                       "lost_reason": {"type": "string"}}, ["lead_key"]),
              _propose_lead_update, writes_proposal=True),
    AgentTool("propose_quotation",
              "Propose a quotation for one lead or customer. The server fills in catalog prices and the total. "
              "An owner or admin approves it and may add a discount; you cannot.",
              _params({"lead_key": _LEAD_KEY,
                       "customer_key": {"type": "string", "description": "e.g. CUST-001, when there is no lead"},
                       "lines": {"type": "array", "items": {"type": "object", "properties": {
                           "product": {"type": "string", "description": "SKU, or product and variant name"},
                           "quantity": {"type": "integer", "minimum": 1}}, "required": ["product", "quantity"]}},
                       "valid_days": {"type": "integer", "minimum": 1, "maximum": MAX_VALID_DAYS},
                       "note": {"type": "string"}}, ["lines"]),
              _propose_quotation, writes_proposal=True),
    AgentTool("low_stock_items",
              "List product variants at or below their low-stock level, with suggested restock units.",
              _params(), _low_stock),
    AgentTool("inventory_lookup",
              "Find stock, price and location for products matching a name, variant or SKU.",
              _params({"query": {"type": "string", "description": "Product name, variant or SKU text."}}),
              _inventory_lookup),
    AgentTool("catalog_overview",
              "Summarize the product catalog: products, variants, total units and prices. "
              "Use as context before writing marketing or content drafts.",
              _params(), _catalog_overview),
    AgentTool("pending_tasks",
              "List open (pending and in-progress) tasks with assignee and due status "
              "(overdue first). Pass assignee to see one person's tasks.",
              _params({"assignee": {"type": "string", "description": "Staff name, e.g. Rahim"}}),
              _pending_tasks),
    AgentTool("finance_today",
              "Today's verified order-cohort finance summary: orders, revenue, receipts, "
              "receivable and expenses in BDT.", _params(), _finance_today),
    AgentTool("period_summary",
              "Verified sales, receipts, receivable and expenses (by category) for the last N "
              "days ending today. Never compute dates yourself; pass the number of days.",
              _params({"days": {"type": "integer", "minimum": 1, "maximum": 90}}, ["days"]),
              _period_days),
    AgentTool("unpaid_orders",
              "List confirmed or delivered orders that still have money to collect, "
              "with outstanding BDT and days outstanding.", _params(), _unpaid_orders),
    AgentTool("inactive_customers",
              "List customer keys with no delivered purchase in the given number of days. "
              "The business rule is 30 days: omit `days` unless the user names another number.",
              _params({"days": {"type": "integer", "minimum": 7, "maximum": 180}}),
              _inactive_customers),
    AgentTool("customer_timeline",
              "Business Memory: one customer's orders, inquiries, quotation requests and "
              "complaints, newest first, with counts.",
              _params({"customer_key": {"type": "string", "description": "e.g. CUST-001"}},
                      ["customer_key"]),
              _customer_timeline),
    AgentTool("propose_task",
              "Propose an internal task for owner approval. Does not create it.",
              _params({
                  "title": {"type": "string"},
                  "category": {"type": "string", "enum": ["operations", "growth", "finance", "general"]},
                  "priority": {"type": "string", "enum": ["critical", "high", "medium", "low"]},
                  "assignee": {"type": "string", "description": "Staff name, only if the user named one"},
                  "due_in_days": {"type": "integer", "minimum": 0, "maximum": 90,
                                  "description": "0 = today, 1 = tomorrow. Never compute dates yourself."},
              }, ["title"]),
              _propose_task, writes_proposal=True),
    AgentTool("propose_stock_adjustment",
              "Propose a stock change for one variant for approval: restock received, customer "
              "return, damaged, lost, or a physical count. Stock changes only after approval.",
              _params({
                  "product": {"type": "string", "description": "SKU (best) or product + variant words"},
                  "reason": {"type": "string", "enum": sorted(STOCK_REASONS)},
                  "quantity_change": {"type": "integer", "minimum": -10000, "maximum": 10000,
                                      "description": "Units added (+) or removed (-)"},
                  "counted_quantity": {"type": "integer", "minimum": 0, "maximum": 100000,
                                       "description": "For count_correction: units physically counted"},
                  "note": {"type": "string", "description": "Short note, e.g. supplier or invoice"},
              }, ["product", "reason"]),
              _propose_stock_adjustment, writes_proposal=True),
    AgentTool("list_workflow_rules",
              "List the shop's workflow rules (low stock → task, unpaid → reminder draft, "
              "inactive → win-back draft), whether each is on, its setting and last run.",
              _params(), _list_workflow_rules),
    AgentTool("propose_workflow_rule",
              "Propose switching a workflow rule on or off (and its day setting) for approval.",
              _params({
                  "rule_type": {"type": "string", "enum": sorted(WORKFLOW_RULES)},
                  "enabled": {"type": "boolean"},
                  "value": {"type": "integer", "minimum": 0, "maximum": 180,
                            "description": "Days setting, only if the user gave one"},
              }, ["rule_type", "enabled"]),
              _propose_workflow_rule, writes_proposal=True),
    AgentTool("run_workflow_rules",
              "Run all switched-on workflow rules now against today's data. Creates proposals "
              "(tasks, drafts) that wait for approval; never executes or sends anything.",
              _params(), _run_workflow_rules, writes_proposal=True),
    AgentTool("supplier_overview",
              "List suppliers with phone, lead time, payment terms and the SKUs they supply "
              "with unit cost (BDT), minimum order and current stock.",
              _params(), _supplier_overview),
    AgentTool("restock_by_supplier",
              "Low-stock variants grouped by preferred supplier with order units (respecting "
              "minimum order), unit cost and totals in BDT. Use before proposing purchase orders.",
              _params(), _restock_by_supplier),
    AgentTool("propose_purchase_order",
              "Propose a purchase-order DRAFT for one supplier for approval. Costs come from the "
              "supplier list. Never sent to the supplier and never paid.",
              _params({
                  "supplier_key": {"type": "string", "description": "e.g. SUP-001"},
                  "lines": {"type": "array", "items": {"type": "object", "properties": {
                      "sku": {"type": "string"},
                      "quantity": {"type": "integer", "minimum": 1, "maximum": 10000}},
                      "required": ["sku", "quantity"]},
                      "description": "Omit to use the low-stock plan for this supplier"},
                  "note": {"type": "string"},
              }, ["supplier_key"]),
              _propose_purchase_order, writes_proposal=True),
    AgentTool("stock_history",
              "Recent recorded stock changes for one variant (who/why/when, newest first).",
              _params({"product": {"type": "string", "description": "SKU or product + variant"}},
                      ["product"]),
              _stock_history),
    AgentTool("propose_task_update",
              "Propose a change to an open task for approval: complete, start, reassign to a "
              "person, or reschedule. Does not change it until approved.",
              _params({
                  "task_key": {"type": "string", "description": "e.g. TASK-001 from pending_tasks"},
                  "change": {"type": "string", "enum": ["complete", "start", "reassign", "reschedule"]},
                  "assignee": {"type": "string", "description": "New assignee, for reassign"},
                  "due_in_days": {"type": "integer", "minimum": 0, "maximum": 90,
                                  "description": "New due date as days from today, for reschedule"},
              }, ["task_key", "change"]),
              _propose_task_update, writes_proposal=True),
    AgentTool("propose_draft",
              "Propose saving a draft (campaign, content, social_post, seo, ad, workflow, job_post, "
              "message) for owner approval. Drafts are never sent or published.",
              _params({
                  "kind": {"type": "string", "enum": [
                      "campaign", "content", "social_post", "seo", "ad", "workflow", "message",
                      "job_post"]},
                  "title": {"type": "string"},
                  "body": {"type": "string"},
                  "channel": {"type": "string"},
                  "pay_link_order_key": {
                      "type": "string",
                      "description": "For a payment reminder about one order: its order key. Put "
                                     "[pay link] in the body; it becomes a secure pay link on approval."},
              }, ["kind", "title", "body"]),
              _propose_draft, writes_proposal=True),
    AgentTool("product_sales",
              "Best-selling products (units, orders, revenue, current stock) and slow movers "
              "(in stock, no sales) for the last N days ending today. Default 30 days.",
              _params({"days": {"type": "integer", "minimum": 7, "maximum": 180}}),
              _product_sales),
    AgentTool("customer_segments",
              "Customers ranked by purchase value over the last N days (default 90), with the "
              "products they bought. Pass product_query to keep only buyers of that product.",
              _params({"days": {"type": "integer", "minimum": 7, "maximum": 365},
                       "product_query": {"type": "string", "description": "e.g. kurti, belt, BP-CAP-GRN"}}),
              _customer_segments),
    AgentTool("appointment_schedule",
              "Booked, completed and cancelled appointments for the next N days (default 7) "
              "from today, with counts per day, the service list and shop hours.",
              _params({"days": {"type": "integer", "minimum": 1, "maximum": 30}}),
              _appointment_schedule),
    AgentTool("free_slots",
              "Free start times for one service on one day (shop hours, no overlaps). "
              "Never work out dates yourself: pass day_offset.",
              _params({"service": {"type": "string", "description": "service_key or name"},
                       "day_offset": {"type": "integer", "minimum": 0, "maximum": 60,
                                      "description": "0 = today, 1 = tomorrow"}},
                      ["service", "day_offset"]),
              _free_slots),
    AgentTool("propose_booking",
              "Propose booking one appointment for approval. Checks the slot is free. "
              "Not booked until approved; the customer is never messaged.",
              _params({"service": {"type": "string", "description": "service_key or name"},
                       "customer": {"type": "string",
                                    "description": "customer_key like CUST-001, or a name"},
                       "day_offset": {"type": "integer", "minimum": 0, "maximum": 60,
                                      "description": "0 = today, 1 = tomorrow"},
                       "time": {"type": "string", "description": "Start time, e.g. 15:30"},
                       "note": {"type": "string"}},
                      ["service", "customer", "day_offset", "time"]),
              _propose_booking, writes_proposal=True),
    AgentTool("propose_appointment_change",
              "Propose rescheduling or cancelling one booked appointment for approval.",
              _params({"appointment_key": {"type": "string", "description": "e.g. APT-001"},
                       "change": {"type": "string", "enum": ["reschedule", "cancel"]},
                       "day_offset": {"type": "integer", "minimum": 0, "maximum": 60,
                                      "description": "New day for reschedule; 0 = today"},
                       "time": {"type": "string", "description": "New start time, e.g. 11:00"}},
                      ["appointment_key", "change"]),
              _propose_appointment_change, writes_proposal=True),
    AgentTool("appointment_reminders",
              "Booked appointments in the next N days (default 1 = tomorrow) that need a "
              "reminder. Reminders are saved as drafts with propose_draft, never sent.",
              _params({"days": {"type": "integer", "minimum": 1, "maximum": 7}}),
              _appointment_reminders),
    AgentTool("cash_flow",
              "Real cash flow for the last N days ending today (default 7): money received by "
              "payment date and method, expenses by category, net cash, money still to collect, "
              "and a day-by-day list. Never compute dates yourself; pass the number of days.",
              _params({"days": {"type": "integer", "minimum": 1, "maximum": 90}}),
              _cash_flow),
    AgentTool("profit_summary",
              "Estimated profit for the last N days ending today (default 30): revenue, cost of "
              "goods from cost prices, gross profit and margin, expenses, net profit, and profit "
              "per product.",
              _params({"days": {"type": "integer", "minimum": 1, "maximum": 90}}),
              _profit_summary),
    AgentTool("invoice_for_order",
              "The invoice for one order: line items, total, payments received and amount due, "
              "plus ready-to-print text.",
              _params({"order_key": {"type": "string", "description": "e.g. ORD-002"}},
                      ["order_key"]),
              _invoice_for_order),
    AgentTool("propose_payment_record",
              "Propose recording money received for one order, for owner or admin approval. "
              "Records only; never moves money or contacts the customer.",
              _params({"order_key": {"type": "string", "description": "e.g. ORD-002"},
                       "method": {"type": "string", "enum": list(PAYMENT_METHODS)},
                       "amount_bdt": {"type": "integer", "minimum": 1,
                                      "description": "Whole taka; omit for the full amount owed"},
                       "paid_days_ago": {"type": "integer", "minimum": 0, "maximum": 30,
                                         "description": "0 = today, 1 = yesterday"},
                       "note": {"type": "string"}},
                      ["order_key", "method"]),
              _propose_payment_record, writes_proposal=True),
    AgentTool("staff_overview",
              "Employees with role, phone, join date, today's attendance, leave balance for this "
              "year (annual allowance, used, remaining; sick and unpaid used) and upcoming leave.",
              _params(), _staff_overview),
    AgentTool("attendance_summary",
              "Attendance counts per employee (present, late, absent, leave) for the last N days "
              "ending today (default 7), with late and absent dates.",
              _params({"days": {"type": "integer", "minimum": 1, "maximum": 31}}),
              _attendance_summary),
    AgentTool("hr_policy",
              "The shop's written HR policy (leave, hours, conduct). Answer policy questions "
              "only from this text.", _params(), _hr_policy),
    AgentTool("my_leave_balance",
              "The caller's own leave balance and upcoming leave (only if their login is linked "
              "to an employee record).", _params(), _my_leave_balance),
    AgentTool("propose_leave_request",
              "Propose leave for approval by an owner or admin. Managers name the employee; "
              "staff request for themselves. Never work out dates: pass start_in_days.",
              _params({"employee_key": {"type": "string",
                                        "description": "EMP-001 or a name (managers only)"},
                       "leave_type": {"type": "string", "enum": list(LEAVE_TYPES)},
                       "start_in_days": {"type": "integer", "minimum": 0, "maximum": 90,
                                         "description": "0 = today, 1 = tomorrow"},
                       "days": {"type": "integer", "minimum": 1, "maximum": 30},
                       "reason": {"type": "string"}},
                      ["leave_type", "start_in_days", "days"]),
              _propose_leave_request, writes_proposal=True),
    AgentTool("job_openings",
              "Job openings with type, location, duties, written requirements, status, days "
              "open and applicant counts by stage.", _params(), _job_openings),
    AgentTool("applicant_summary",
              "Applicants (optionally for one opening and/or stage) with source, date applied, "
              "stage, experience, skills, notes and which written requirements their skills "
              "mention. Facts only, in application order.",
              _params({"opening_key": {"type": "string", "description": "e.g. JOB-001"},
                       "stage": {"type": "string", "enum": ["new", "screening", "interview",
                                                            "offer", "hired", "not_selected",
                                                            "withdrawn"]}}),
              _applicant_summary),
    AgentTool("staff_performance",
              "Per-employee facts for the last N days ending today (default 30): tasks completed, "
              "on time, late (with days late), completed without a due date, on-time rate, open "
              "and overdue tasks now, and attendance counts. Employee order; facts only.",
              _params({"days": {"type": "integer", "minimum": 7, "maximum": 90},
                       "employee_key": {"type": "string", "description": "EMP-001 or a name"}}),
              _staff_performance),
)}
