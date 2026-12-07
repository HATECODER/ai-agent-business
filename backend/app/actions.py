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
    require_permission,
)
from backend.app.database import tenant_transaction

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
    kind: Literal["campaign", "content", "social_post", "seo", "ad", "workflow", "message"]
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=10, max_length=8000)
    channel: str | None = Field(default=None, max_length=40)


ACTION_PAYLOADS: dict[str, type[BaseModel]] = {
    "create_task": TaskPayload,
    "save_draft": DraftPayload,
    "update_task": UpdateTaskPayload,
}

ACTION_APPROVAL_PERMISSION: dict[str, Permission] = {
    "create_task": Permission.APPROVE_OPERATIONS,
    "save_draft": Permission.APPROVE_CAMPAIGN_DRAFT,
    "update_task": Permission.APPROVE_OPERATIONS,
}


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
        return model.model_validate(payload).model_dump(mode="json")
    except ValidationError as error:
        raise ProposalRejected("The proposed action has invalid fields.") from error


class ProposalStore(Protocol):
    def propose(self, authority: TenantAuthority, agent_id: str, action_type: str,
                payload: dict) -> Proposal: ...

    def list_pending(self, authority: TenantAuthority) -> list[Proposal]: ...

    def approve(self, authority: TenantAuthority, proposal_id: UUID,
                correlation_id: str) -> Proposal: ...

    def reject(self, authority: TenantAuthority, proposal_id: UUID,
               correlation_id: str) -> Proposal: ...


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
    connection.execute(
        text("""
            INSERT INTO drafts (id, tenant_id, proposal_id, agent_id, kind, title, body, channel)
            VALUES (:id, :tenant_id, :proposal_id, :agent_id, :kind, :title, :body, :channel)
        """),
        {
            "id": draft_id, "tenant_id": UUID(authority.tenant_id),
            "proposal_id": proposal.id, "agent_id": proposal.agent_id,
            "kind": payload.kind, "title": payload.title, "body": payload.body,
            "channel": payload.channel,
        },
    )
    return {"draft_id": str(draft_id), "kind": payload.kind, "status": "draft",
            "note": "Saved as a draft only. Nothing was sent or published."}


EXECUTORS: dict[str, Executor] = {
    "create_task": _execute_create_task,
    "save_draft": _execute_save_draft,
    "update_task": _execute_update_task,
}


@dataclass
class DatabaseProposalStore:
    engine: Engine
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    def propose(self, authority: TenantAuthority, agent_id: str, action_type: str,
                payload: dict) -> Proposal:
        require_permission(authority, Permission.COPILOT_USE)
        clean = validate_payload(action_type, payload)
        digest = payload_hash(clean)
        key = hashlib.sha256(
            f"{authority.membership_id}|{action_type}|{digest}".encode()
        ).hexdigest()
        now = self.clock()
        try:
            with tenant_transaction(self.engine, authority) as connection:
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
                            action_type, payload, payload_hash, idempotency_key, status, expires_at)
                        VALUES (:id, :tenant_id, :membership_id, :agent_id, :action_type,
                            CAST(:payload AS jsonb), :hash, :key, 'pending', :expires_at)
                        RETURNING *
                    """),
                    {
                        "id": uuid4(), "tenant_id": UUID(authority.tenant_id),
                        "membership_id": UUID(authority.membership_id), "agent_id": agent_id,
                        "action_type": action_type, "payload": canonical(clean),
                        "hash": digest, "key": key, "expires_at": now + PROPOSAL_TTL,
                    },
                ).mappings().one()
                _audit(connection, authority, "action.proposed", row["id"], "pending", "agent")
                return _row_to_proposal(row)
        except SQLAlchemyError as error:
            raise ActionUnavailable("Proposal store unavailable.") from error

    def list_pending(self, authority: TenantAuthority) -> list[Proposal]:
        require_permission(authority, Permission.APPROVALS_READ)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                rows = connection.execute(
                    text("""
                        SELECT * FROM action_proposals
                        WHERE tenant_id = :t AND status = 'pending' AND expires_at > :now
                        ORDER BY created_at LIMIT 50
                    """),
                    {"t": UUID(authority.tenant_id), "now": self.clock()},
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
                    connection.execute(
                        text("UPDATE action_proposals SET status = 'expired', decided_at = :now WHERE id = :id"),
                        {"now": now, "id": proposal_id},
                    )
                    _audit(connection, authority, "action.expired", proposal_id, "expired", correlation_id)
                    raise ProposalRejected("Proposal expired. Ask the agent again to create a new one.")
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
                    {"now": self.clock(), "m": UUID(authority.membership_id), "id": proposal_id},
                ).mappings().one()
                _audit(connection, authority, "action.rejected", proposal_id, "rejected", correlation_id)
                return _row_to_proposal(updated)
        except (ProposalRejected, AuthorizationDenied):
            raise
        except SQLAlchemyError as error:
            raise ActionUnavailable("Proposal store unavailable.") from error
