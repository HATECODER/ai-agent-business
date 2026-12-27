"""Payload-bound agent proposals: propose -> owner approves -> execute once, audited.

Ported from the prototype's ``services/actions.py`` onto PostgreSQL row-level
security. An AI agent may only *propose*; nothing executes until a member with
the matching approval permission confirms the exact stored payload.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import (
    AuthorizationDenied,
    Permission,
    TenantAuthority,
    granted_permissions,
    require_permission,
)
from backend.app.bookings import local_start, parse_time, within_hours
from backend.app.business_date import BUSINESS_TIMEZONE
from backend.app.database import tenant_transaction
from backend.app.inventory_import import ImportApplyRejected, apply_import
from backend.app.leads import LeadRejected, UpdateLeadPayload, apply_lead_update
from backend.app.next_actions import DRAFTED_TODAY, SUBJECT_KEY, follow_up_person
from backend.app.pay_links import (
    PAY_LINK_PLACEHOLDER,
    PayRejected,
    insert_pay_link,
    mark_claim_recorded,
    public_app_url,
)
from backend.app.quotations import (
    ConvertQuotationPayload,
    DraftQuotationPayload,
    QuotationRejected,
    apply_convert_quotation,
    apply_draft_quotation,
)
from backend.app.workflows import RULES as WORKFLOW_RULES
from backend.app.workflows import RuleType, WorkflowRuleInvalid, upsert_rule, validate_params

PROPOSAL_TTL = timedelta(hours=1)


class ActionUnavailable(RuntimeError):
    """The proposal store could not be reached; details stay server-side."""


class ProposalRejected(ValueError):
    """A proposal request or decision is invalid; the message is safe to show."""


def _clean_name(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class TaskPayload(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    category: Literal["operations", "growth", "finance", "general"] = "general"
    priority: Literal["critical", "high", "medium", "low"] = "medium"
    assignee: str | None = Field(default=None, min_length=2, max_length=80)
    due_date: date | None = None

    _assignee = field_validator("assignee", mode="before")(_clean_name)


class UpdateTaskPayload(BaseModel):
    """An approved change to an existing open task: never its title, key or category."""

    task_key: str = Field(min_length=3, max_length=120, pattern=r"^[A-Za-z0-9-]+$")
    change: Literal["complete", "start", "reassign", "reschedule"]
    task_title: str = Field(default="", max_length=200)
    assignee: str | None = Field(default=None, min_length=2, max_length=80)
    due_date: date | None = None

    _assignee = field_validator("assignee", mode="before")(_clean_name)

    @model_validator(mode="after")
    def _fields_match_change(self) -> "UpdateTaskPayload":
        if self.change == "reassign" and self.assignee is None:
            raise ValueError("reassign needs an assignee")
        if self.change == "reschedule" and self.due_date is None:
            raise ValueError("reschedule needs a due date")
        if self.change in ("complete", "start") and (self.assignee or self.due_date):
            raise ValueError("complete and start change only the status")
        return self


class DraftPayload(BaseModel):
    kind: Literal["campaign", "content", "social_post", "seo", "ad", "workflow", "message",
                  "job_post", "follow_up"]
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=10, max_length=8000)
    channel: str | None = Field(default=None, max_length=40)
    # On approval, "[pay link]" in the body becomes a fresh pay link for this order.
    pay_link_order_key: str | None = Field(default=None, max_length=120)
    # A follow-up message: the lead or customer it is for, and the day it was written.
    follow_up_for: str | None = Field(default=None, pattern=SUBJECT_KEY)
    follow_up_on: date | None = None

    @model_validator(mode="after")
    def _follow_up_names_a_person(self) -> "DraftPayload":
        if (self.kind == "follow_up") != bool(self.follow_up_for and self.follow_up_on):
            raise ValueError("only a follow-up names a person and a day")
        return self


STOCK_REASONS = {
    "restock_received": "Restock received",
    "customer_return": "Customer return",
    "damaged": "Damaged",
    "lost": "Lost or missing",
    "count_correction": "Stock count correction",
}
MAX_STOCK_CHANGE = 10_000


class AdjustStockPayload(BaseModel):
    """A stock change for one inventory balance, bound to the quantity seen when proposed."""

    inventory_id: UUID
    sku: str = Field(min_length=1, max_length=120)
    location: str = Field(default="", max_length=120)
    quantity_before: int = Field(ge=0)
    quantity_change: int = Field(ge=-MAX_STOCK_CHANGE, le=MAX_STOCK_CHANGE)
    reason: Literal["restock_received", "customer_return", "damaged", "lost", "count_correction"]
    note: str = Field(default="", max_length=160)

    _note = field_validator("note", mode="before")(lambda v: " ".join(str(v or "").split()))

    @model_validator(mode="after")
    def _sane_change(self) -> "AdjustStockPayload":
        if self.quantity_change == 0:
            raise ValueError("quantity_change cannot be 0")
        if self.quantity_before + self.quantity_change < 0:
            raise ValueError("stock cannot go below 0")
        if self.reason in ("restock_received", "customer_return") and self.quantity_change < 0:
            raise ValueError("restock and returns add stock")
        if self.reason in ("damaged", "lost") and self.quantity_change > 0:
            raise ValueError("damaged and lost remove stock")
        return self


class SetWorkflowRulePayload(BaseModel):
    rule_type: RuleType
    enabled: bool
    params: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _valid_params(self) -> "SetWorkflowRulePayload":
        try:
            self.params = validate_params(self.rule_type, self.params)
        except WorkflowRuleInvalid as error:
            raise ValueError(str(error)) from error
        return self


class PurchaseLinePayload(BaseModel):
    sku: str = Field(min_length=1, max_length=120)
    quantity: int = Field(ge=1, le=10_000)
    unit_cost_minor: int = Field(gt=0)


class DraftPurchaseOrderPayload(BaseModel):
    """A purchase-order draft for one supplier; costs are re-checked when approved."""

    supplier_key: str = Field(min_length=1, max_length=40)
    supplier_name: str = Field(default="", max_length=120)
    lines: list[PurchaseLinePayload] = Field(min_length=1, max_length=30)
    total_minor: int = Field(gt=0)
    note: str = Field(default="", max_length=200)

    _note = field_validator("note", mode="before")(lambda v: " ".join(str(v or "").split()))

    @model_validator(mode="after")
    def _consistent(self) -> "DraftPurchaseOrderPayload":
        skus = [line.sku.upper() for line in self.lines]
        if len(set(skus)) != len(skus):
            raise ValueError("each SKU may appear once")
        if self.total_minor != sum(line.quantity * line.unit_cost_minor for line in self.lines):
            raise ValueError("total does not match the lines")
        return self


_HHMM = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"


def _check_slot(day: date | None, start_time: str | None, minutes: int) -> None:
    at = parse_time(start_time or "")
    if day is None or at is None:
        raise ValueError("a date and start time are needed")
    if not within_hours(day, at, minutes):
        raise ValueError("the appointment must fit inside shop hours 10:00-20:00 "
                         "and start on a quarter hour")


class BookAppointmentPayload(BaseModel):
    """A new appointment for one service; duration and free time are re-checked on approval."""

    service_key: str = Field(min_length=1, max_length=40)
    service_name: str = Field(default="", max_length=120)
    customer_key: str | None = Field(default=None, min_length=1, max_length=120)
    customer_name: str = Field(min_length=2, max_length=120)
    day: date
    start_time: str = Field(pattern=_HHMM)
    duration_minutes: int = Field(ge=15, le=480)
    note: str = Field(default="", max_length=200)

    _name = field_validator("customer_name", mode="before")(lambda v: " ".join(str(v or "").split()))
    _note = field_validator("note", mode="before")(lambda v: " ".join(str(v or "").split()))

    @model_validator(mode="after")
    def _in_hours(self) -> "BookAppointmentPayload":
        _check_slot(self.day, self.start_time, self.duration_minutes)
        return self


class ChangeAppointmentPayload(BaseModel):
    """Reschedule or cancel one booked appointment, bound to the start time seen when proposed."""

    appointment_key: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9-]+$")
    change: Literal["reschedule", "cancel"]
    starts_at_before: datetime
    customer_name: str = Field(default="", max_length=120)
    service_name: str = Field(default="", max_length=120)
    duration_minutes: int = Field(ge=15, le=480)
    day: date | None = None
    start_time: str | None = Field(default=None, pattern=_HHMM)

    @model_validator(mode="after")
    def _fields_match_change(self) -> "ChangeAppointmentPayload":
        if self.change == "cancel" and (self.day or self.start_time):
            raise ValueError("cancel takes no new time")
        if self.change == "reschedule":
            _check_slot(self.day, self.start_time, self.duration_minutes)
        return self



PAYMENT_METHODS = ("cash", "bkash", "nagad", "card", "bank", "other")


class RecordPaymentPayload(BaseModel):
    """Money received for one order, bound to the outstanding amount seen when proposed."""

    order_key: str = Field(min_length=1, max_length=120)
    customer_key: str = Field(default="", max_length=120)
    amount_minor: int = Field(gt=0)
    method: Literal["cash", "bkash", "nagad", "card", "bank", "other"]
    paid_on: date
    outstanding_before_minor: int = Field(gt=0)
    note: str = Field(default="", max_length=160)
    # Set when the payment comes from a customer's pay-page report; approval closes it.
    claim_id: UUID | None = None

    _note = field_validator("note", mode="before")(lambda v: " ".join(str(v or "").split()))

    @model_validator(mode="after")
    def _not_more_than_owed(self) -> "RecordPaymentPayload":
        if self.amount_minor > self.outstanding_before_minor:
            raise ValueError("payment is more than the amount still owed")
        return self



class RequestLeavePayload(BaseModel):
    """Leave for one employee; overlap and the annual balance are re-checked on approval."""

    employee_key: str = Field(min_length=1, max_length=40)
    employee_name: str = Field(default="", max_length=80)
    leave_type: Literal["annual", "sick", "unpaid"]
    start_date: date
    end_date: date
    days: int = Field(ge=1, le=30)
    reason: str = Field(default="", max_length=200)

    _reason = field_validator("reason", mode="before")(lambda v: " ".join(str(v or "").split()))

    @model_validator(mode="after")
    def _consistent_days(self) -> "RequestLeavePayload":
        if (self.end_date - self.start_date).days + 1 != self.days:
            raise ValueError("days must match the start and end dates")
        return self


class ApplyInventoryImportPayload(BaseModel):
    """Apply one validated CSV preview, bound to the file's digest and counts."""

    preview_id: UUID
    filename: str = Field(min_length=1, max_length=200)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    new_rows: int = Field(ge=0, le=10_000)
    change_rows: int = Field(ge=0, le=10_000)
    unchanged_rows: int = Field(ge=0, le=10_000)
    price_differences: int = Field(ge=0, le=10_000)


ACTION_PAYLOADS: dict[str, type[BaseModel]] = {
    "create_task": TaskPayload,
    "save_draft": DraftPayload,
    "update_task": UpdateTaskPayload,
    "adjust_stock": AdjustStockPayload,
    "set_workflow_rule": SetWorkflowRulePayload,
    "draft_purchase_order": DraftPurchaseOrderPayload,
    "book_appointment": BookAppointmentPayload,
    "change_appointment": ChangeAppointmentPayload,
    "record_payment": RecordPaymentPayload,
    "request_leave": RequestLeavePayload,
    "apply_inventory_import": ApplyInventoryImportPayload,
    "update_lead": UpdateLeadPayload,
    "draft_quotation": DraftQuotationPayload,
    "convert_quotation": ConvertQuotationPayload,
}

ACTION_APPROVAL_PERMISSION: dict[str, Permission] = {
    "create_task": Permission.APPROVE_OPERATIONS,
    "save_draft": Permission.APPROVE_CAMPAIGN_DRAFT,
    "update_task": Permission.APPROVE_OPERATIONS,
    "adjust_stock": Permission.INVENTORY_ADJUST,
    "set_workflow_rule": Permission.APPROVE_OPERATIONS,
    "draft_purchase_order": Permission.APPROVE_OPERATIONS,
    "book_appointment": Permission.APPROVE_OPERATIONS,
    "change_appointment": Permission.APPROVE_OPERATIONS,
    # Money: only owners and admins may confirm a payment was received.
    "record_payment": Permission.FINANCE_RECORD_PAYMENT,
    # Staff decisions: only owners and admins approve leave.
    "request_leave": Permission.PEOPLE_MANAGE,
    # Bulk stock changes need the same permission as a single stock change.
    "apply_inventory_import": Permission.INVENTORY_ADJUST,
    "update_lead": Permission.LEADS_MANAGE,
    # Prices, discounts and orders promised to a customer.
    "draft_quotation": Permission.QUOTES_APPROVE,
    "convert_quotation": Permission.QUOTES_APPROVE,
}


def approvable_actions(authority: TenantAuthority) -> list[str]:
    """The action types this member may decide; nothing else is shown to them."""
    granted = granted_permissions(authority)
    return [action for action, needed in ACTION_APPROVAL_PERMISSION.items() if needed in granted]


class Proposal(BaseModel):
    id: UUID
    agent_id: str
    action_type: str
    payload: dict
    status: str
    created_at: datetime
    expires_at: datetime
    result: dict | None = None


def canonical(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def payload_hash(payload: dict) -> str:
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()


def validate_payload(action_type: str, payload: dict) -> dict:
    model = ACTION_PAYLOADS.get(action_type)
    if model is None:
        raise ProposalRejected("Unsupported action.")
    try:
        clean = model.model_validate(payload).model_dump(mode="json")
    except ValidationError as error:
        raise ProposalRejected("The proposed action has invalid fields.") from error
    # Optional links added later stay out of the payload when unused, so older payloads
    # (and their hashes) are unchanged.
    for key in ("claim_id", "pay_link_order_key", "follow_up_for", "follow_up_on"):
        if clean.get(key, "") is None:
            del clean[key]
    return clean


class ProposalStore(Protocol):
    def propose(self, authority: TenantAuthority, agent_id: str, action_type: str,
                payload: dict, required: Permission = Permission.COPILOT_USE) -> Proposal: ...

    def list_pending(self, authority: TenantAuthority) -> list[Proposal]: ...

    def approve(self, authority: TenantAuthority, proposal_id: UUID,
                correlation_id: str) -> Proposal: ...

    def reject(self, authority: TenantAuthority, proposal_id: UUID,
               correlation_id: str) -> Proposal: ...

    def replace(self, authority: TenantAuthority, proposal_id: UUID, payload: dict,
                required: Permission, correlation_id: str) -> Proposal: ...


def _row_to_proposal(row) -> Proposal:
    return Proposal(
        id=row["id"], agent_id=row["agent_id"], action_type=row["action_type"],
        payload=row["payload"], status=row["status"], created_at=row["created_at"],
        expires_at=row["expires_at"], result=row["result"],
    )


def _audit(connection: Connection, authority: TenantAuthority, event_type: str,
           proposal_id: UUID, outcome: str, correlation_id: str) -> None:
    connection.execute(
        text("""
            INSERT INTO audit_events (id, tenant_id, membership_id, identity_id,
                event_type, target_type, target_id, outcome, correlation_id)
            VALUES (:id, :tenant_id, :membership_id, :identity_id,
                :event_type, 'proposal', :target_id, :outcome, :correlation_id)
        """),
        {
            "id": uuid4(), "tenant_id": UUID(authority.tenant_id),
            "membership_id": UUID(authority.membership_id),
            "identity_id": UUID(authority.identity_id), "event_type": event_type,
            "target_id": str(proposal_id), "outcome": outcome,
            "correlation_id": correlation_id[:80],
        },
    )


def _todays_follow_up(connection: Connection, authority: TenantAuthority, person: str, day: str,
                      now: datetime) -> Proposal | None:
    """One follow-up per person per day, whoever asks: the one still waiting, or a refusal when it
    was already approved. A rejected one may be written again."""
    tenant = UUID(authority.tenant_id)
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                       {"k": f"followup:{tenant}:{person}:{day}"})
    rows = connection.execute(text(DRAFTED_TODAY), {"t": tenant, "day": day, "now": now}).mappings()
    row = next((r for r in rows if r["person"] == person), None)
    if row is None:
        # One that nobody decided in time still holds the person's place in uq_proposals_follow_up.
        for late in connection.execute(text("""
                UPDATE action_proposals SET status = 'expired', decided_at = :now
                WHERE tenant_id = :t AND follow_up_person = :p AND payload->>'follow_up_on' = :day
                  AND status = 'pending' AND expires_at <= :now RETURNING id
        """), {"t": tenant, "p": person, "day": day, "now": now}).scalars().all():
            _audit(connection, authority, "action.expired", late, "expired", "follow-up")
        return None
    if row["status"] == "succeeded":
        raise ProposalRejected("A follow-up for this person was already drafted today. It is on the Drafts page.")
    return _row_to_proposal(connection.execute(
        text("SELECT * FROM action_proposals WHERE tenant_id = :t AND id = :id"), {"t": tenant, "id": row["id"]}).mappings().one())


Executor = Callable[[Connection, TenantAuthority, Proposal], dict]


def _execute_create_task(connection: Connection, authority: TenantAuthority,
                         proposal: Proposal) -> dict:
    payload = TaskPayload.model_validate(proposal.payload)
    task_key = f"AGT-{str(proposal.id)[:8].upper()}"
    connection.execute(
        text("""
            INSERT INTO tasks (id, tenant_id, task_key, title, category, priority, status,
                assignee, due_date, source_reference, source_version, observed_at)
            VALUES (:id, :tenant_id, :task_key, :title, :category, :priority, 'pending',
                :assignee, :due_date, 'bizpilot-agent', :version, CURRENT_TIMESTAMP)
        """),
        {
            "id": uuid4(), "tenant_id": UUID(authority.tenant_id), "task_key": task_key,
            "title": payload.title, "category": payload.category,
            "priority": payload.priority, "assignee": payload.assignee,
            "due_date": payload.due_date, "version": str(proposal.id),
        },
    )
    result = {"task_key": task_key, "title": payload.title}
    if payload.assignee:
        result["assignee"] = payload.assignee
    if payload.due_date:
        result["due_date"] = payload.due_date.isoformat()
    return result


_TASK_CHANGES = {
    "complete": "status = 'completed', completed_at = CURRENT_TIMESTAMP",
    "start": "status = 'in_progress'",
    "reassign": "assignee = :assignee",
    "reschedule": "due_date = :due_date",
}


def _execute_update_task(connection: Connection, authority: TenantAuthority,
                         proposal: Proposal) -> dict:
    payload = UpdateTaskPayload.model_validate(proposal.payload)
    # The SET clause comes only from the fixed _TASK_CHANGES map, never from input.
    row = connection.execute(
        text(
            "UPDATE tasks SET " + _TASK_CHANGES[payload.change]  # nosec B608
            + ", updated_at = CURRENT_TIMESTAMP "
            "WHERE tenant_id = :t AND task_key = :k AND status IN ('pending', 'in_progress') "
            "RETURNING task_key, title, status, assignee, due_date"
        ),
        {"t": UUID(authority.tenant_id), "k": payload.task_key,
         "assignee": payload.assignee, "due_date": payload.due_date},
    ).mappings().one_or_none()
    if row is None:
        raise ProposalRejected(
            f"Task {payload.task_key} was not found or is already completed. Nothing was changed."
        )
    return {"task_key": row["task_key"], "title": row["title"], "status": row["status"],
            "assignee": row["assignee"],
            "due_date": row["due_date"].isoformat() if row["due_date"] else None}


def _execute_save_draft(connection: Connection, authority: TenantAuthority,
                        proposal: Proposal) -> dict:
    payload = DraftPayload.model_validate(proposal.payload)
    draft_id = uuid4()
    body, link_note = payload.body, ""
    if payload.pay_link_order_key and PAY_LINK_PLACEHOLDER in body:
        if not public_app_url():
            link_note = " Pay links are not configured, so [pay link] was left in the text."
        else:
            try:
                link = insert_pay_link(connection, authority, payload.pay_link_order_key)
                body = body.replace(PAY_LINK_PLACEHOLDER, link.url)
                link_note = f" A pay link for {link.order_key} was added (valid 30 days)."
            except PayRejected as error:
                link_note = f" No pay link was added: {error}"
    connection.execute(
        text("""
            INSERT INTO drafts (id, tenant_id, proposal_id, agent_id, kind, title, body, channel, lead_id)
            VALUES (:id, :tenant_id, :proposal_id, :agent_id, :kind, :title, :body, :channel,
                (SELECT id FROM leads WHERE tenant_id = :tenant_id AND lead_key = CAST(:person AS text)))
        """),
        {
            "id": draft_id, "tenant_id": UUID(authority.tenant_id),
            "proposal_id": proposal.id, "agent_id": proposal.agent_id,
            "kind": payload.kind, "title": payload.title, "body": body,
            "channel": payload.channel, "person": payload.follow_up_for,
        },
    )
    return {"draft_id": str(draft_id), "kind": payload.kind, "status": "draft",
            "note": "Saved as a draft only. Nothing was sent or published." + link_note}


def _execute_adjust_stock(connection: Connection, authority: TenantAuthority,
                          proposal: Proposal) -> dict:
    payload = AdjustStockPayload.model_validate(proposal.payload)
    tenant = UUID(authority.tenant_id)
    balance = connection.execute(
        text("""
            SELECT b.id, b.variant_id, b.location_id, b.quantity, v.sku
            FROM inventory_balances b
            JOIN product_variants v ON v.tenant_id = b.tenant_id AND v.id = b.variant_id
            WHERE b.tenant_id = :t AND b.id = :id
            FOR UPDATE OF b
        """),
        {"t": tenant, "id": payload.inventory_id},
    ).mappings().one_or_none()
    if balance is None or balance["sku"] != payload.sku:
        raise ProposalRejected(f"Stock record for {payload.sku} was not found. Nothing was changed.")
    if balance["quantity"] != payload.quantity_before:
        raise ProposalRejected(
            f"{payload.sku} stock changed from {payload.quantity_before} to {balance['quantity']} "
            "since this was proposed. Reject it and ask the agent again. Nothing was changed."
        )
    after = balance["quantity"] + payload.quantity_change
    if after < 0:
        raise ProposalRejected("Stock cannot go below 0. Nothing was changed.")
    connection.execute(
        text("""
            UPDATE inventory_balances
            SET quantity = :after, record_version = record_version + 1,
                updated_at = CURRENT_TIMESTAMP
            WHERE tenant_id = :t AND id = :id
        """),
        {"after": after, "t": tenant, "id": balance["id"]},
    )
    reason = STOCK_REASONS[payload.reason] + (f": {payload.note}" if payload.note else "")
    connection.execute(
        text("""
            INSERT INTO inventory_movements (id, tenant_id, balance_id, variant_id, location_id,
                actor_type, membership_id, quantity_before, quantity_delta, quantity_after,
                reason, source_kind, source_reference, source_version, idempotency_key)
            VALUES (:id, :t, :b, :v, :l, 'member', :m, :before, :delta, :after,
                :reason, 'manual', 'bizpilot-agent', :version, :key)
        """),
        {"id": uuid4(), "t": tenant, "b": balance["id"], "v": balance["variant_id"],
         "l": balance["location_id"], "m": UUID(authority.membership_id),
         "before": balance["quantity"], "delta": payload.quantity_change, "after": after,
         "reason": reason[:200], "version": str(proposal.id),
         "key": f"proposal:{proposal.id}"},
    )
    return {"sku": payload.sku, "quantity_before": balance["quantity"],
            "quantity_change": payload.quantity_change, "quantity_after": after,
            "reason": reason[:200]}


def _execute_set_workflow_rule(connection: Connection, authority: TenantAuthority,
                               proposal: Proposal) -> dict:
    payload = SetWorkflowRulePayload.model_validate(proposal.payload)
    row = upsert_rule(connection, authority, payload.rule_type, payload.enabled, payload.params)
    return {"rule_type": row["rule_type"], "name": WORKFLOW_RULES[row["rule_type"]].name,
            "enabled": row["enabled"], "params": dict(row["params"]),
            "note": "Rules run only when you click Run now; their results are proposals."}


def _execute_draft_purchase_order(connection: Connection, authority: TenantAuthority,
                                  proposal: Proposal) -> dict:
    payload = DraftPurchaseOrderPayload.model_validate(proposal.payload)
    tenant = UUID(authority.tenant_id)
    supplier = connection.execute(
        text("SELECT id, name FROM suppliers WHERE tenant_id = :t AND supplier_key = :k AND active"),
        {"t": tenant, "k": payload.supplier_key},
    ).mappings().one_or_none()
    if supplier is None:
        raise ProposalRejected(f"Supplier {payload.supplier_key} was not found. Nothing was saved.")
    current = {
        row["sku"].upper(): row
        for row in connection.execute(
            text("""
                SELECT v.id AS variant_id, v.sku, p.name || ' ' || v.name AS product_name,
                    sp.unit_cost_minor
                FROM supplier_products sp
                JOIN product_variants v ON v.tenant_id = sp.tenant_id AND v.id = sp.variant_id
                JOIN products p ON p.tenant_id = v.tenant_id AND p.id = v.product_id
                WHERE sp.tenant_id = :t AND sp.supplier_id = :s
            """),
            {"t": tenant, "s": supplier["id"]},
        ).mappings()
    }
    for line in payload.lines:
        row = current.get(line.sku.upper())
        if row is None:
            raise ProposalRejected(
                f"{line.sku} is not supplied by {supplier['name']}. Nothing was saved.")
        if row["unit_cost_minor"] != line.unit_cost_minor:
            raise ProposalRejected(
                f"{line.sku} cost changed from BDT {line.unit_cost_minor // 100:,} to "
                f"BDT {row['unit_cost_minor'] // 100:,} since this was proposed. Reject it and "
                "ask again. Nothing was saved.")
    po_id = uuid4()
    po_key = f"PO-{str(proposal.id)[:8].upper()}"
    connection.execute(
        text("""
            INSERT INTO purchase_order_drafts (id, tenant_id, po_key, proposal_id, supplier_id,
                note, total_minor, created_by_membership_id)
            VALUES (:id, :t, :k, :p, :s, :note, :total, :m)
        """),
        {"id": po_id, "t": tenant, "k": po_key, "p": proposal.id, "s": supplier["id"],
         "note": payload.note, "total": payload.total_minor, "m": UUID(authority.membership_id)},
    )
    for number, line in enumerate(payload.lines, start=1):
        row = current[line.sku.upper()]
        connection.execute(
            text("""
                INSERT INTO purchase_order_draft_lines (tenant_id, po_id, line_no, variant_id,
                    sku, product_name, quantity, unit_cost_minor, line_total_minor)
                VALUES (:t, :po, :n, :v, :sku, :name, :q, :c, :total)
            """),
            {"t": tenant, "po": po_id, "n": number, "v": row["variant_id"], "sku": row["sku"],
             "name": row["product_name"][:240], "q": line.quantity, "c": line.unit_cost_minor,
             "total": line.quantity * line.unit_cost_minor},
        )
    return {"po_key": po_key, "supplier": supplier["name"], "lines": len(payload.lines),
            "total_bdt": payload.total_minor // 100,
            "note": "Draft only. BizPilot did not send or pay anything."}


def _lock_calendar(connection: Connection, tenant: UUID) -> None:
    """Serialize bookings per tenant so two approvals cannot take the same slot."""
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                       {"k": f"bizpilot-calendar:{tenant}"})


def _clash(connection: Connection, tenant: UUID, start: datetime, end: datetime,
           ignore: UUID | None = None) -> str | None:
    row = connection.execute(
        text("""
            SELECT appointment_key FROM appointments
            WHERE tenant_id = :t AND status = 'booked' AND starts_at < :end AND ends_at > :start
              AND (CAST(:ignore AS uuid) IS NULL OR id <> CAST(:ignore AS uuid))
            ORDER BY starts_at LIMIT 1
        """),
        {"t": tenant, "start": start, "end": end, "ignore": ignore},
    ).first()
    return row[0] if row else None


def _slot_text(start: datetime) -> str:
    return start.astimezone(BUSINESS_TIMEZONE).strftime("%Y-%m-%d %H:%M")


def _execute_book_appointment(connection: Connection, authority: TenantAuthority,
                              proposal: Proposal) -> dict:
    payload = BookAppointmentPayload.model_validate(proposal.payload)
    tenant = UUID(authority.tenant_id)
    _lock_calendar(connection, tenant)
    service = connection.execute(
        text("SELECT id, name, duration_minutes FROM services "
             "WHERE tenant_id = :t AND service_key = :k AND active"),
        {"t": tenant, "k": payload.service_key},
    ).mappings().one_or_none()
    if service is None:
        raise ProposalRejected(f"Service {payload.service_key} was not found. Nothing was booked.")
    if service["duration_minutes"] != payload.duration_minutes:
        raise ProposalRejected(
            f"{service['name']} now takes {service['duration_minutes']} minutes, not "
            f"{payload.duration_minutes}. Reject it and ask again. Nothing was booked.")
    customer_id, customer_name = None, payload.customer_name
    if payload.customer_key:
        customer = connection.execute(
            text("SELECT id, display_name FROM customers WHERE tenant_id = :t AND customer_key = :k"),
            {"t": tenant, "k": payload.customer_key},
        ).mappings().one_or_none()
        if customer is None:
            raise ProposalRejected(
                f"Customer {payload.customer_key} was not found. Nothing was booked.")
        customer_id, customer_name = customer["id"], customer["display_name"]
    start = local_start(payload.day, parse_time(payload.start_time))
    end = start + timedelta(minutes=payload.duration_minutes)
    taken = _clash(connection, tenant, start, end)
    if taken:
        raise ProposalRejected(
            f"{_slot_text(start)} is no longer free ({taken} is booked then). Reject it and "
            "ask for another time. Nothing was booked.")
    key = f"APT-{str(proposal.id)[:8].upper()}"
    connection.execute(
        text("""
            INSERT INTO appointments (id, tenant_id, appointment_key, service_id, customer_id,
                customer_name, starts_at, ends_at, status, note, proposal_id, source_reference)
            VALUES (:id, :t, :k, :s, :c, :name, :start, :end, 'booked', :note, :p,
                'bizpilot-agent')
        """),
        {"id": uuid4(), "t": tenant, "k": key, "s": service["id"], "c": customer_id,
         "name": customer_name[:120], "start": start, "end": end, "note": payload.note,
         "p": proposal.id},
    )
    return {"appointment_key": key, "service": service["name"], "customer": customer_name,
            "starts": _slot_text(start), "ends": end.astimezone(BUSINESS_TIMEZONE).strftime("%H:%M"), "status": "booked",
            "note": "Booked in BizPilot only. The customer was not messaged."}


def _execute_change_appointment(connection: Connection, authority: TenantAuthority,
                                proposal: Proposal) -> dict:
    payload = ChangeAppointmentPayload.model_validate(proposal.payload)
    tenant = UUID(authority.tenant_id)
    _lock_calendar(connection, tenant)
    row = connection.execute(
        text("""
            SELECT id, appointment_key, customer_name, starts_at, ends_at, status
            FROM appointments WHERE tenant_id = :t AND appointment_key = :k FOR UPDATE
        """),
        {"t": tenant, "k": payload.appointment_key},
    ).mappings().one_or_none()
    if row is None or row["status"] != "booked":
        raise ProposalRejected(
            f"Appointment {payload.appointment_key} was not found or is no longer booked. "
            "Nothing was changed.")
    if row["starts_at"] != payload.starts_at_before:
        raise ProposalRejected(
            f"Appointment {payload.appointment_key} was moved since this was proposed. Reject "
            "it and ask again. Nothing was changed.")
    if payload.change == "cancel":
        connection.execute(
            text("UPDATE appointments SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP "
                 "WHERE tenant_id = :t AND id = :id"),
            {"t": tenant, "id": row["id"]},
        )
        return {"appointment_key": row["appointment_key"], "customer": row["customer_name"],
                "status": "cancelled", "was": _slot_text(row["starts_at"]),
                "note": "Cancelled in BizPilot only. The customer was not messaged."}
    start = local_start(payload.day, parse_time(payload.start_time))
    end = start + (row["ends_at"] - row["starts_at"])
    taken = _clash(connection, tenant, start, end, ignore=row["id"])
    if taken:
        raise ProposalRejected(
            f"{_slot_text(start)} is no longer free ({taken} is booked then). Reject it and "
            "ask for another time. Nothing was changed.")
    connection.execute(
        text("UPDATE appointments SET starts_at = :start, ends_at = :end, "
             "updated_at = CURRENT_TIMESTAMP WHERE tenant_id = :t AND id = :id"),
        {"start": start, "end": end, "t": tenant, "id": row["id"]},
    )
    return {"appointment_key": row["appointment_key"], "customer": row["customer_name"],
            "status": "booked", "starts": _slot_text(start), "ends": end.astimezone(BUSINESS_TIMEZONE).strftime("%H:%M"),
            "note": "Rescheduled in BizPilot only. The customer was not messaged."}



def _execute_record_payment(connection: Connection, authority: TenantAuthority,
                            proposal: Proposal) -> dict:
    payload = RecordPaymentPayload.model_validate(proposal.payload)
    tenant = UUID(authority.tenant_id)
    order = connection.execute(
        text("""
            SELECT id, order_key, status, total_amount_minor, amount_received_minor
            FROM orders WHERE tenant_id = :t AND order_key = :k FOR UPDATE
        """),
        {"t": tenant, "k": payload.order_key},
    ).mappings().one_or_none()
    if order is None or order["status"] not in ("confirmed", "delivered"):
        raise ProposalRejected(
            f"Order {payload.order_key} was not found or is not confirmed or delivered. "
            "Nothing was recorded.")
    outstanding = order["total_amount_minor"] - order["amount_received_minor"]
    if outstanding != payload.outstanding_before_minor:
        raise ProposalRejected(
            f"{payload.order_key} now has BDT {outstanding // 100:,} outstanding, not "
            f"BDT {payload.outstanding_before_minor // 100:,}. Reject it and ask again. "
            "Nothing was recorded.")
    key = f"PAY-{str(proposal.id)[:8].upper()}"
    connection.execute(
        text("""
            INSERT INTO payments (id, tenant_id, payment_key, order_id, paid_on, amount_minor,
                method, source_reference, source_version, proposal_id, recorded_by_membership_id)
            VALUES (:id, :t, :k, :o, :paid_on, :amount, :method, 'bizpilot-agent', :version,
                :p, :m)
        """),
        {"id": uuid4(), "t": tenant, "k": key, "o": order["id"], "paid_on": payload.paid_on,
         "amount": payload.amount_minor, "method": payload.method, "version": str(proposal.id),
         "p": proposal.id, "m": UUID(authority.membership_id)},
    )
    connection.execute(
        text("UPDATE orders SET amount_received_minor = amount_received_minor + :amount "
             "WHERE tenant_id = :t AND id = :id"),
        {"amount": payload.amount_minor, "t": tenant, "id": order["id"]},
    )
    if payload.claim_id is not None:
        try:
            mark_claim_recorded(connection, authority, payload.claim_id, proposal.id, payload.method)
        except PayRejected as error:
            raise ProposalRejected(f"{error} Nothing was recorded.") from error
    left = outstanding - payload.amount_minor
    return {"payment_key": key, "order_key": order["order_key"],
            "amount_bdt": payload.amount_minor // 100, "method": payload.method,
            "paid_on": payload.paid_on.isoformat(), "outstanding_after_bdt": left // 100,
            "status": "paid in full" if left == 0 else "partly paid",
            "note": "Recorded in BizPilot only. No money was moved and no receipt was sent."}



def _execute_request_leave(connection: Connection, authority: TenantAuthority,
                           proposal: Proposal) -> dict:
    payload = RequestLeavePayload.model_validate(proposal.payload)
    tenant = UUID(authority.tenant_id)
    employee = connection.execute(
        text("SELECT id, name, annual_leave_days FROM employees "
             "WHERE tenant_id = :t AND employee_key = :k AND active"),
        {"t": tenant, "k": payload.employee_key},
    ).mappings().one_or_none()
    if employee is None:
        raise ProposalRejected(f"Employee {payload.employee_key} was not found. Nothing was saved.")
    # One leave decision per employee at a time, so two approvals cannot both pass the checks.
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                       {"k": f"bizpilot-leave:{tenant}:{employee['id']}"})
    clash = connection.execute(
        text("""
            SELECT request_key FROM leave_requests
            WHERE tenant_id = :t AND employee_id = :e AND status = 'approved'
              AND start_date <= :end AND end_date >= :start
            ORDER BY start_date LIMIT 1
        """),
        {"t": tenant, "e": employee["id"], "start": payload.start_date, "end": payload.end_date},
    ).scalar_one_or_none()
    if clash:
        raise ProposalRejected(
            f"{employee['name']} already has approved leave {clash} on those dates. "
            "Nothing was saved.")
    remaining = None
    if payload.leave_type == "annual":
        used = connection.execute(
            text("""
                SELECT COALESCE(SUM(days), 0) FROM leave_requests
                WHERE tenant_id = :t AND employee_id = :e AND status = 'approved'
                  AND leave_type = 'annual'
                  AND EXTRACT(YEAR FROM start_date) = :year
            """),
            {"t": tenant, "e": employee["id"], "year": payload.start_date.year},
        ).scalar_one()
        remaining = employee["annual_leave_days"] - int(used)
        if payload.days > remaining:
            raise ProposalRejected(
                f"{employee['name']} has {max(0, remaining)} annual leave day(s) left, not "
                f"{payload.days}. Nothing was saved.")
    key = f"LV-{str(proposal.id)[:8].upper()}"
    connection.execute(
        text("""
            INSERT INTO leave_requests (id, tenant_id, request_key, employee_id, leave_type,
                start_date, end_date, days, status, reason, proposal_id,
                decided_by_membership_id, source_reference)
            VALUES (:id, :t, :k, :e, :type, :start, :end, :days, 'approved', :reason, :p, :m,
                'bizpilot-agent')
        """),
        {"id": uuid4(), "t": tenant, "k": key, "e": employee["id"], "type": payload.leave_type,
         "start": payload.start_date, "end": payload.end_date, "days": payload.days,
         "reason": payload.reason, "p": proposal.id, "m": UUID(authority.membership_id)},
    )
    result = {"request_key": key, "employee": employee["name"], "leave_type": payload.leave_type,
              "start_date": payload.start_date.isoformat(), "end_date": payload.end_date.isoformat(),
              "days": payload.days, "status": "approved"}
    if remaining is not None:
        result["annual_remaining_after"] = remaining - payload.days
    return result


def _execute_apply_inventory_import(connection: Connection, authority: TenantAuthority,
                                    proposal: Proposal) -> dict:
    payload = ApplyInventoryImportPayload.model_validate(proposal.payload).model_dump(mode="json")
    try:
        return apply_import(connection, authority, proposal.id, payload)
    except ImportApplyRejected as error:
        raise ProposalRejected(str(error)) from error


def _execute_update_lead(connection: Connection, authority: TenantAuthority, proposal: Proposal) -> dict:
    try:
        return apply_lead_update(connection, authority, proposal.payload)
    except LeadRejected as error:
        raise ProposalRejected(str(error)) from error


def _execute_draft_quotation(connection: Connection, authority: TenantAuthority, proposal: Proposal) -> dict:
    try:
        return apply_draft_quotation(connection, authority, proposal.id, proposal.payload)
    except QuotationRejected as error:
        raise ProposalRejected(str(error)) from error


def _execute_convert_quotation(connection: Connection, authority: TenantAuthority, proposal: Proposal) -> dict:
    try:
        return apply_convert_quotation(connection, authority, proposal.payload)
    except QuotationRejected as error:
        raise ProposalRejected(str(error)) from error


EXECUTORS: dict[str, Executor] = {
    "create_task": _execute_create_task,
    "save_draft": _execute_save_draft,
    "update_task": _execute_update_task,
    "adjust_stock": _execute_adjust_stock,
    "set_workflow_rule": _execute_set_workflow_rule,
    "draft_purchase_order": _execute_draft_purchase_order,
    "book_appointment": _execute_book_appointment,
    "change_appointment": _execute_change_appointment,
    "record_payment": _execute_record_payment,
    "request_leave": _execute_request_leave,
    "apply_inventory_import": _execute_apply_inventory_import,
    "update_lead": _execute_update_lead,
    "draft_quotation": _execute_draft_quotation,
    "convert_quotation": _execute_convert_quotation,
}


@dataclass
class DatabaseProposalStore:
    engine: Engine
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    def propose(self, authority: TenantAuthority, agent_id: str, action_type: str,
                payload: dict, required: Permission = Permission.COPILOT_USE) -> Proposal:
        """Store a pending proposal. Agents need copilot use; a screen passes its own permission."""
        clean = self._checked(authority, action_type, payload, required)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                return self._insert(connection, authority, agent_id, action_type, clean, required)
        except SQLAlchemyError as error:
            raise ActionUnavailable("Proposal store unavailable.") from error

    def replace(self, authority: TenantAuthority, proposal_id: UUID, payload: dict,
                required: Permission, correlation_id: str) -> Proposal:
        """Reject a waiting proposal and store its changed version in one transaction, so there is
        never a moment when both can be approved."""
        try:
            with tenant_transaction(self.engine, authority) as connection:
                row = self._locked(connection, authority, proposal_id)
                clean = self._checked(authority, row["action_type"], payload, required)
                if row["status"] != "pending" or row["expires_at"] <= self.clock():
                    raise ProposalRejected("This proposal is no longer waiting for approval.")
                if payload_hash(clean) == row["payload_hash"]:
                    return _row_to_proposal(row)
                self._reject(connection, authority, row, correlation_id)
                return self._insert(connection, authority, row["agent_id"], row["action_type"], clean, required)
        except SQLAlchemyError as error:
            raise ActionUnavailable("Proposal store unavailable.") from error

    @staticmethod
    def _checked(authority: TenantAuthority, action_type: str, payload: dict, required: Permission) -> dict:
        require_permission(authority, required)
        clean = validate_payload(action_type, payload)
        if clean.get("discount_minor") and required != Permission.QUOTES_APPROVE:
            raise ProposalRejected("Only an owner or admin can give a discount, on the approval card.")
        return clean

    def _insert(self, connection: Connection, authority: TenantAuthority, agent_id: str, action_type: str,
                clean: dict, required: Permission) -> Proposal:
        digest = payload_hash(clean)
        key = hashlib.sha256(
            f"{authority.membership_id}|{action_type}|{digest}".encode()
        ).hexdigest()
        now = self.clock()
        person = None
        if clean.get("follow_up_for"):
            person = follow_up_person(connection, UUID(authority.tenant_id), clean["follow_up_for"])
            waiting = _todays_follow_up(connection, authority, person, clean["follow_up_on"], now)
            if waiting is not None:
                return waiting
        existing = connection.execute(
            text("SELECT * FROM action_proposals WHERE tenant_id = :t AND idempotency_key = :k"),
            {"t": UUID(authority.tenant_id), "k": key},
        ).mappings().one_or_none()
        if existing is not None and existing["status"] == "pending" and existing["expires_at"] > now:
            return _row_to_proposal(existing)
        if existing is not None:
            key = hashlib.sha256(f"{key}|{now.isoformat()}".encode()).hexdigest()
        row = connection.execute(
            text("""
                INSERT INTO action_proposals (id, tenant_id, membership_id, agent_id,
                    action_type, payload, payload_hash, idempotency_key, status, expires_at, follow_up_person)
                VALUES (:id, :tenant_id, :membership_id, :agent_id, :action_type,
                    CAST(:payload AS jsonb), :hash, :key, 'pending', :expires_at, :person)
                RETURNING *
            """),
            {
                "id": uuid4(), "tenant_id": UUID(authority.tenant_id),
                "membership_id": UUID(authority.membership_id), "agent_id": agent_id,
                "action_type": action_type, "payload": canonical(clean),
                "hash": digest, "key": key, "expires_at": now + PROPOSAL_TTL, "person": person,
            },
        ).mappings().one()
        _audit(connection, authority, "action.proposed", row["id"], "pending",
               "agent" if required == Permission.COPILOT_USE else "member")
        return _row_to_proposal(row)

    def list_pending(self, authority: TenantAuthority) -> list[Proposal]:
        """Proposals this member may decide. Payloads can hold pay or leave details."""
        require_permission(authority, Permission.APPROVALS_READ)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                rows = connection.execute(
                    text("""
                        SELECT * FROM action_proposals
                        WHERE tenant_id = :t AND status = 'pending' AND expires_at > :now
                          AND action_type = ANY(CAST(:actions AS text[]))
                        ORDER BY created_at LIMIT 50
                    """),
                    {"t": UUID(authority.tenant_id), "now": self.clock(),
                     "actions": approvable_actions(authority)},
                ).mappings().all()
        except SQLAlchemyError as error:
            raise ActionUnavailable("Proposal store unavailable.") from error
        return [_row_to_proposal(row) for row in rows]

    def _locked(self, connection: Connection, authority: TenantAuthority, proposal_id: UUID):
        row = connection.execute(
            text("SELECT * FROM action_proposals WHERE tenant_id = :t AND id = :id FOR UPDATE"),
            {"t": UUID(authority.tenant_id), "id": proposal_id},
        ).mappings().one_or_none()
        if row is None:
            raise ProposalRejected("Proposal was not found.")
        return row

    def approve(self, authority: TenantAuthority, proposal_id: UUID,
                correlation_id: str) -> Proposal:
        decided = self._execute_or_expire(authority, proposal_id, correlation_id)
        if decided.status == "expired":
            raise ProposalRejected("Proposal expired. Ask the agent again to create a new one.")
        return decided

    def _execute_or_expire(self, authority: TenantAuthority, proposal_id: UUID,
                           correlation_id: str) -> Proposal:
        """Returns an expired proposal instead of raising, so its status and audit row commit."""
        now = self.clock()
        try:
            with tenant_transaction(self.engine, authority) as connection:
                row = self._locked(connection, authority, proposal_id)
                permission = ACTION_APPROVAL_PERMISSION.get(row["action_type"])
                if permission is None:
                    raise ProposalRejected("Unsupported action.")
                require_permission(authority, permission)
                if row["status"] == "succeeded":
                    return _row_to_proposal(row)
                if row["status"] != "pending":
                    raise ProposalRejected(f"Proposal cannot be approved from status '{row['status']}'.")
                if row["expires_at"] <= now:
                    expired = connection.execute(
                        text("UPDATE action_proposals SET status = 'expired', decided_at = :now "
                             "WHERE id = :id RETURNING *"),
                        {"now": now, "id": proposal_id},
                    ).mappings().one()
                    _audit(connection, authority, "action.expired", proposal_id, "expired", correlation_id)
                    return _row_to_proposal(expired)
                if payload_hash(row["payload"]) != row["payload_hash"]:
                    raise ProposalRejected("Proposal integrity check failed.")
                proposal = _row_to_proposal(row)
                connection.execute(
                    text("""
                        INSERT INTO action_executions (id, tenant_id, proposal_id,
                            idempotency_key, payload_hash, status)
                        VALUES (:id, :t, :p, :k, :h, 'executing')
                    """),
                    {"id": uuid4(), "t": UUID(authority.tenant_id), "p": proposal_id,
                     "k": row["idempotency_key"], "h": row["payload_hash"]},
                )
                result = EXECUTORS[row["action_type"]](connection, authority, proposal)
                connection.execute(
                    text("""
                        UPDATE action_executions SET status = 'succeeded',
                            result = CAST(:r AS jsonb), completed_at = :now
                        WHERE tenant_id = :t AND proposal_id = :p
                    """),
                    {"r": json.dumps(result, ensure_ascii=False), "now": now,
                     "t": UUID(authority.tenant_id), "p": proposal_id},
                )
                updated = connection.execute(
                    text("""
                        UPDATE action_proposals SET status = 'succeeded', decided_at = :now,
                            decided_by_membership_id = :m, result = CAST(:r AS jsonb)
                        WHERE id = :id RETURNING *
                    """),
                    {"now": now, "m": UUID(authority.membership_id),
                     "r": json.dumps(result, ensure_ascii=False), "id": proposal_id},
                ).mappings().one()
                _audit(connection, authority, "action.executed", proposal_id, "succeeded", correlation_id)
                return _row_to_proposal(updated)
        except (ProposalRejected, AuthorizationDenied):
            raise
        except (SQLAlchemyError, ValidationError) as error:
            raise ActionUnavailable("Proposal could not be executed.") from error

    def reject(self, authority: TenantAuthority, proposal_id: UUID,
               correlation_id: str) -> Proposal:
        try:
            with tenant_transaction(self.engine, authority) as connection:
                row = self._locked(connection, authority, proposal_id)
                return self._reject(connection, authority, row, correlation_id)
        except (ProposalRejected, AuthorizationDenied):
            raise
        except SQLAlchemyError as error:
            raise ActionUnavailable("Proposal store unavailable.") from error

    def _reject(self, connection: Connection, authority: TenantAuthority, row, correlation_id: str) -> Proposal:
        permission = ACTION_APPROVAL_PERMISSION.get(row["action_type"])
        if permission is None:
            raise ProposalRejected("Unsupported action.")
        require_permission(authority, permission)
        if row["status"] != "pending":
            raise ProposalRejected("Only pending proposals can be rejected.")
        updated = connection.execute(
            text("""
                UPDATE action_proposals SET status = 'rejected', decided_at = :now,
                    decided_by_membership_id = :m
                WHERE id = :id RETURNING *
            """),
            {"now": self.clock(), "m": UUID(authority.membership_id), "id": row["id"]},
        ).mappings().one()
        _audit(connection, authority, "action.rejected", row["id"], "rejected", correlation_id)
        return _row_to_proposal(updated)
