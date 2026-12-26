"""Workflow rules: fixed templates that turn verified data into proposals when run.

A rule never executes anything by itself. "Run now" reads the same deterministic
readers the agents use and files ordinary proposals (tasks, drafts) that wait for
approval. No model call is involved, so a run is fast, repeatable and free.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import (
    AuthorizationDenied,
    Permission,
    TenantAuthority,
    require_permission,
)
from backend.app.database import tenant_transaction
from backend.app.inventory import read_all_inventory
from backend.app.next_actions import follow_up_message, follow_up_payload

if TYPE_CHECKING:  # pragma: no cover
    from backend.app.actions import Proposal
    from backend.app.agents.tools import AgentServices

RuleType = Literal["low_stock_task", "unpaid_reminder", "inactive_winback", "daily_follow_ups"]
WORKFLOW_AGENT_ID = "workflow"
MAX_REMINDERS_PER_RUN = 10
RESTOCK_TITLE_PREFIX = "Restock review"


@dataclass(frozen=True)
class RuleParam:
    name: str
    label: str
    default: int
    minimum: int
    maximum: int


@dataclass(frozen=True)
class RuleTemplate:
    rule_type: RuleType
    name: str
    description: str
    produces: str
    param: RuleParam | None = None


RULES: dict[str, RuleTemplate] = {
    "low_stock_task": RuleTemplate(
        "low_stock_task", "Low stock → restock task",
        "When any variant is at or below its low-stock threshold, propose one restock review "
        "task listing the SKUs and suggested units (skipped while such a task is still open).",
        "Create task proposal",
    ),
    "unpaid_reminder": RuleTemplate(
        "unpaid_reminder", "Unpaid order → payment reminder draft",
        "For each confirmed or delivered order with money still due for at least N days, "
        "propose a polite payment reminder message draft. Nothing is sent.",
        "Save draft proposals (message)",
        RuleParam("min_days", "Unpaid for at least (days, 0 = any)", 0, 0, 90),
    ),
    "inactive_winback": RuleTemplate(
        "inactive_winback", "Inactive customers → win-back campaign draft",
        "When customers have not bought for N days, propose one win-back campaign draft "
        "naming them, with an [offer] placeholder. Nothing is sent.",
        "Save draft proposal (campaign)",
        RuleParam("days", "Inactive for (days)", 30, 7, 180),
    ),
    "daily_follow_ups": RuleTemplate(
        "daily_follow_ups", "Today's follow-ups → message drafts",
        "For each person on today's follow-up list, propose one short message draft. Someone who "
        "already has a draft today is skipped. Nothing is sent.",
        "Save draft proposals (follow-up)",
    ),
}


class WorkflowUnavailable(RuntimeError):
    """The workflow store could not be reached."""


class WorkflowRuleInvalid(ValueError):
    """A rule type or parameter is invalid; the message is safe to show."""


def validate_params(rule_type: str, params: dict | None) -> dict[str, int]:
    template = RULES.get(rule_type)
    if template is None:
        raise WorkflowRuleInvalid("Unknown workflow rule.")
    params = params or {}
    if template.param is None:
        if params:
            raise WorkflowRuleInvalid("This rule has no settings.")
        return {}
    unknown = set(params) - {template.param.name}
    if unknown:
        raise WorkflowRuleInvalid(f"Unknown setting: {sorted(unknown)[0]}.")
    value = params.get(template.param.name, template.param.default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise WorkflowRuleInvalid(f"{template.param.label} must be a whole number.")
    if not template.param.minimum <= value <= template.param.maximum:
        raise WorkflowRuleInvalid(
            f"{template.param.label} must be {template.param.minimum}–{template.param.maximum}."
        )
    return {template.param.name: value}


class WorkflowRule(BaseModel):
    rule_type: RuleType
    name: str
    description: str
    produces: str
    enabled: bool
    params: dict[str, int]
    param_name: str | None = None
    param_label: str | None = None
    param_min: int | None = None
    param_max: int | None = None
    last_run_at: datetime | None = None
    last_run_summary: str | None = None


def _rule(rule_type: str, row: dict | None) -> WorkflowRule:
    template = RULES[rule_type]
    param = template.param
    params = validate_params(rule_type, dict(row["params"])) if row else validate_params(rule_type, {})
    return WorkflowRule(
        rule_type=template.rule_type, name=template.name, description=template.description,
        produces=template.produces, enabled=bool(row and row["enabled"]), params=params,
        param_name=param.name if param else None, param_label=param.label if param else None,
        param_min=param.minimum if param else None, param_max=param.maximum if param else None,
        last_run_at=row["last_run_at"] if row else None,
        last_run_summary=row["last_run_summary"] if row else None,
    )


def upsert_rule(connection: Connection, authority: TenantAuthority, rule_type: str,
                enabled: bool, params: dict) -> dict:
    """Shared by the settings API and approved set_workflow_rule proposals."""
    clean = validate_params(rule_type, params)
    return connection.execute(
        text("""
            INSERT INTO workflow_rules (tenant_id, rule_type, enabled, params,
                updated_by_membership_id)
            VALUES (:t, :r, :e, CAST(:p AS jsonb), :m)
            ON CONFLICT (tenant_id, rule_type) DO UPDATE SET
                enabled = EXCLUDED.enabled, params = EXCLUDED.params,
                updated_by_membership_id = EXCLUDED.updated_by_membership_id,
                updated_at = CURRENT_TIMESTAMP
            RETURNING rule_type, enabled, params, last_run_at, last_run_summary
        """),
        {"t": UUID(authority.tenant_id), "r": rule_type, "e": enabled,
         "p": json.dumps(clean), "m": UUID(authority.membership_id)},
    ).mappings().one()


class WorkflowStore(Protocol):
    def list(self, authority: TenantAuthority) -> list[WorkflowRule]: ...

    def save(self, authority: TenantAuthority, rule_type: str, enabled: bool, params: dict,
             correlation_id: str) -> WorkflowRule: ...

    def record_run(self, authority: TenantAuthority, summaries: dict[str, str]) -> None: ...


@dataclass
class DatabaseWorkflowStore:
    engine: Engine

    def list(self, authority: TenantAuthority) -> list[WorkflowRule]:
        require_permission(authority, Permission.TASKS_READ)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                rows = {
                    row["rule_type"]: dict(row)
                    for row in connection.execute(
                        text("SELECT rule_type, enabled, params, last_run_at, last_run_summary "
                             "FROM workflow_rules WHERE tenant_id = :t"),
                        {"t": UUID(authority.tenant_id)},
                    ).mappings()
                }
        except SQLAlchemyError as error:
            raise WorkflowUnavailable("Workflows unavailable.") from error
        return [_rule(rule_type, rows.get(rule_type)) for rule_type in RULES]

    def save(self, authority: TenantAuthority, rule_type: str, enabled: bool, params: dict,
             correlation_id: str) -> WorkflowRule:
        require_permission(authority, Permission.TASKS_MANAGE)
        validate_params(rule_type, params)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                row = upsert_rule(connection, authority, rule_type, enabled, params)
                connection.execute(
                    text("""
                        INSERT INTO audit_events (id, tenant_id, membership_id, identity_id,
                            event_type, target_type, target_id, outcome, correlation_id)
                        VALUES (gen_random_uuid(), :t, :m, :i, 'workflow_rule.updated',
                            'workflow_rule', :r, :o, :c)
                    """),
                    {"t": UUID(authority.tenant_id), "m": UUID(authority.membership_id),
                     "i": UUID(authority.identity_id), "r": rule_type,
                     "o": "enabled" if enabled else "disabled", "c": correlation_id[:80]},
                )
        except SQLAlchemyError as error:
            raise WorkflowUnavailable("Workflows unavailable.") from error
        return _rule(rule_type, dict(row))

    def record_run(self, authority: TenantAuthority, summaries: dict[str, str]) -> None:
        require_permission(authority, Permission.TASKS_MANAGE)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                for rule_type, summary in summaries.items():
                    connection.execute(
                        text("UPDATE workflow_rules SET last_run_at = CURRENT_TIMESTAMP, "
                             "last_run_summary = :s WHERE tenant_id = :t AND rule_type = :r"),
                        {"s": summary[:300], "t": UUID(authority.tenant_id), "r": rule_type},
                    )
        except SQLAlchemyError as error:
            raise WorkflowUnavailable("Workflows unavailable.") from error


# ── runner ──────────────────────────────────────────────────────────────────

class RuleResult(BaseModel):
    rule_type: str
    name: str
    status: Literal["proposed", "nothing_to_do", "skipped", "error"]
    message: str
    proposal_ids: list[str] = []


@dataclass
class WorkflowRun:
    results: list[RuleResult] = field(default_factory=list)
    proposals: list[Proposal] = field(default_factory=list)

    @property
    def summaries(self) -> dict[str, str]:
        return {r.rule_type: r.message for r in self.results}


def _shop(services: AgentServices, authority: TenantAuthority):
    loader = getattr(services, "profile", None)
    if loader is None:
        return None
    try:
        return loader(authority)
    except Exception:  # noqa: BLE001 - a missing profile only changes wording
        return None


def _low_stock(services, authority, today: date, _params: dict) -> tuple[str, list[tuple[str, dict]]]:
    if services.inventory is None:
        raise LookupError("inventory")
    items = sorted(read_all_inventory(services.inventory, authority, low_stock_only=True),
                   key=lambda i: (i.quantity, i.sku))
    if not items:
        return "No variants are at or below their low-stock threshold.", []
    if services.tasks is not None:
        for task in services.tasks(authority).tasks:
            if task.title.startswith(RESTOCK_TITLE_PREFIX):
                return (f"{len(items)} low-stock variants, but {task.task_key} "
                        f"('{task.title[:60]}') is still open.", [])
    suggested = sum(max(0, 2 * i.low_stock_threshold - i.quantity) for i in items)
    out = sum(1 for i in items if i.quantity == 0)
    skus = ", ".join(i.sku for i in items[:6]) + (" …" if len(items) > 6 else "")
    title = f"{RESTOCK_TITLE_PREFIX}: {len(items)} low-stock variants ({skus})"
    payload = {"title": title[:200], "category": "operations",
               "priority": "high" if out else "medium",
               "due_date": (today + timedelta(days=1)).isoformat()}
    return (f"{len(items)} low-stock variants ({out} out of stock, {suggested} suggested units).",
            [("create_task", payload)])


def _unpaid(services, authority, today: date, params: dict) -> tuple[str, list[tuple[str, dict]]]:
    if services.unpaid_orders is None:
        raise LookupError("unpaid_orders")
    min_days = params["min_days"]
    orders = [o for o in services.unpaid_orders(authority, today).orders
              if o.days_outstanding >= min_days]
    if not orders:
        return f"No orders unpaid for {min_days}+ days.", []
    profile = _shop(services, authority)
    shop = profile.shop_name if profile else "[shop name]"
    pay = profile.payment_methods if profile and profile.payment_methods else "[payment methods]"
    drafts = []
    for order in orders[:MAX_REMINDERS_PER_RUN]:
        body = (
            f"Assalamu alaikum! This is a friendly reminder from {shop} about order "
            f"{order.order_key} from {order.order_date:%d %b %Y}. BDT {order.outstanding_bdt:,} "
            f"is still due (total BDT {order.total_bdt:,}, received BDT {order.received_bdt:,}). "
            f"You can pay by {pay}, or here: [pay link] . Please ignore this if you have already "
            "paid. Thank you!"
        )
        drafts.append(("save_draft", {"kind": "message",
                                      "title": f"Payment reminder: {order.order_key} ({order.customer_key})",
                                      "body": body, "pay_link_order_key": order.order_key}))
    total = sum(o.outstanding_bdt for o in orders)
    return (f"{len(orders)} unpaid orders, BDT {total:,} outstanding; "
            f"{len(drafts)} reminder drafts proposed.", drafts)


def _inactive(services, authority, today: date, params: dict) -> tuple[str, list[tuple[str, dict]]]:
    if services.inactive_customers is None:
        raise LookupError("inactive_customers")
    days = params["days"]
    keys = services.inactive_customers(authority, today, days).inactive_customer_keys
    if not keys:
        return f"No customers inactive for {days}+ days.", []
    profile = _shop(services, authority)
    shop = profile.shop_name if profile else "[shop name]"
    body = (
        f"Audience: {len(keys)} customers with no delivered purchase in {days}+ days: "
        f"{', '.join(keys[:20])}.\n\n"
        f"Message: Assalamu alaikum! We miss you at {shop}. New arrivals are in and we have "
        f"[offer] for you this week. Reply to this message to order. Thank you!\n\n"
        "Fill in [offer] before sending. BizPilot does not send messages."
    )
    return (f"{len(keys)} customers inactive for {days}+ days.",
            [("save_draft", {"kind": "campaign",
                             "title": f"Win-back: {len(keys)} customers inactive {days}+ days",
                             "body": body})])


def _follow_ups(services, authority, today: date, _params: dict) -> tuple[str, list[tuple[str, dict]]]:
    if services.next_actions is None:
        raise LookupError("next_actions")
    actions = services.next_actions.list(authority, today).actions
    if not actions:
        return "Nobody needs a follow-up today.", []
    # Website chats are answered in the Inbox.
    due = [a for a in actions if a.rule != "open_handoff" and not a.drafted_today]
    profile = _shop(services, authority)
    shop = profile.shop_name if profile else "[shop name]"
    return (f"{len(actions)} people to follow up with; {len(due)} new message drafts proposed.",
            [("save_draft", follow_up_payload(a.subject_key, a.name, follow_up_message(a, shop))) for a in due])


_RUNNERS = {"daily_follow_ups": _follow_ups, "low_stock_task": _low_stock, "unpaid_reminder": _unpaid, "inactive_winback": _inactive}


def run_workflows(authority: TenantAuthority, services: AgentServices, today: date,
                  rules: list[WorkflowRule]) -> WorkflowRun:
    """Evaluate enabled rules and file their proposals. Never executes anything."""
    require_permission(authority, Permission.TASKS_MANAGE)
    run = WorkflowRun()
    if services.proposals is None:
        raise WorkflowUnavailable("Approvals unavailable.")
    for rule in (r for r in rules if r.enabled):
        try:
            message, actions = _RUNNERS[rule.rule_type](services, authority, today, rule.params)
            ids = []
            for action_type, payload in actions:
                proposal = services.proposals.propose(authority, WORKFLOW_AGENT_ID, action_type, payload)
                run.proposals.append(proposal)
                ids.append(str(proposal.id))
            status = "proposed" if ids else "nothing_to_do"
            run.results.append(RuleResult(rule_type=rule.rule_type, name=rule.name,
                                          status=status, message=message, proposal_ids=ids))
        except AuthorizationDenied:
            run.results.append(RuleResult(rule_type=rule.rule_type, name=rule.name,
                                          status="skipped",
                                          message="Your role cannot read the data this rule needs."))
        except Exception as error:  # noqa: BLE001 - one broken rule must not stop the others
            detail = str(error) if isinstance(error, ValueError) else "Source data unavailable."
            run.results.append(RuleResult(rule_type=rule.rule_type, name=rule.name,
                                          status="error", message=detail[:200]))
    return run


def describe(rule: WorkflowRule) -> dict[str, Any]:
    """Compact rule view for agent tools."""
    return {"rule_type": rule.rule_type, "name": rule.name, "enabled": rule.enabled,
            "settings": rule.params, "description": rule.description,
            "last_run_summary": rule.last_run_summary}
