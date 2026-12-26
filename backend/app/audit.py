"""Read-only activity timeline over the append-only ``audit_events`` table.

Owners and admins see every event in their workspace. Operations and growth hold
``audit.read`` for their own domain only: the decisions they could have made themselves.
Any event type not listed here stays owner/admin only.
"""

from collections.abc import Callable
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.actions import approvable_actions
from backend.app.authorization import (
    GrantScope,
    Permission,
    TenantAuthority,
    granted_permissions,
    require_permission,
)
from backend.app.database import tenant_transaction

# Events other than proposal decisions that a domain role may see, and the grant that shows them.
DOMAIN_EVENTS: dict[str, Permission] = {
    "workflow_rule.updated": Permission.APPROVE_OPERATIONS,
    "lead.created": Permission.LEADS_LOG,
    "lead.imported": Permission.LEADS_LOG,
    "quotation.shared": Permission.LEADS_LOG,
    "quotation.cancelled": Permission.LEADS_LOG,
    "follow_up.dismissed": Permission.LEADS_LOG,
    "handoff.assigned": Permission.INBOX_READ,
    "handoff.resolved": Permission.INBOX_READ,
}


class AuditUnavailable(RuntimeError):
    """The timeline could not be read; details stay server-side."""


class AuditEvent(BaseModel):
    id: UUID
    occurred_at: datetime
    event_type: str
    target_type: str
    target_id: str | None
    outcome: str
    # Set for proposal events: what was asked for and which agent asked.
    action_type: str | None
    agent_id: str | None
    # The email is only for members who may see the member list. The role is today's role.
    actor_email: str | None
    actor_role: str | None
    is_you: bool


class AuditPage(BaseModel):
    events: list[AuditEvent]
    next_cursor: UUID | None = None
    limit: int = Field(ge=1, le=100)


AuditReader = Callable[[TenantAuthority, int, UUID | None], AuditPage]


def visible_event_types(authority: TenantAuthority) -> list[str]:
    granted = granted_permissions(authority)
    return [event for event, needed in DOMAIN_EVENTS.items() if needed in granted]


def database_audit_reader(engine: Engine) -> AuditReader:
    def read(authority: TenantAuthority, limit: int, before: UUID | None) -> AuditPage:
        scope = require_permission(authority, Permission.AUDIT_READ)
        if not 1 <= limit <= 100:
            raise ValueError("Audit page size is invalid.")
        shows_email = Permission.MEMBERS_READ in granted_permissions(authority)
        try:
            with tenant_transaction(engine, authority) as connection:
                rows = connection.execute(
                    text("""
                        SELECT event.id, event.occurred_at, event.event_type, event.target_type,
                            event.target_id, event.outcome,
                            proposal.action_type, proposal.agent_id,
                            CASE WHEN :shows_email THEN member.email END AS actor_email,
                            member.role AS actor_role,
                            COALESCE(event.membership_id = :me, false) AS is_you
                        FROM audit_events AS event
                        LEFT JOIN memberships AS member
                          ON member.tenant_id = event.tenant_id AND member.id = event.membership_id
                        LEFT JOIN action_proposals AS proposal
                          ON proposal.tenant_id = event.tenant_id
                         AND proposal.id = CASE WHEN event.target_type = 'proposal'
                                                THEN CAST(event.target_id AS uuid) END
                        WHERE event.tenant_id = :t
                          AND (:sees_all
                               OR event.event_type = ANY(CAST(:event_types AS text[]))
                               OR proposal.action_type = ANY(CAST(:actions AS text[])))
                          AND (CAST(:before AS uuid) IS NULL
                               OR (event.occurred_at, event.id) < (
                                   SELECT cursor.occurred_at, cursor.id FROM audit_events AS cursor
                                   WHERE cursor.tenant_id = :t AND cursor.id = CAST(:before AS uuid)))
                        ORDER BY event.occurred_at DESC, event.id DESC
                        LIMIT :fetch_limit
                    """),
                    {
                        "t": UUID(authority.tenant_id), "me": UUID(authority.membership_id),
                        "shows_email": shows_email, "sees_all": scope == GrantScope.ALL,
                        "event_types": visible_event_types(authority),
                        "actions": approvable_actions(authority),
                        "before": str(before) if before else None, "fetch_limit": limit + 1,
                    },
                ).mappings().all()
        except SQLAlchemyError as error:
            raise AuditUnavailable("Activity unavailable.") from error
        events = [AuditEvent.model_validate(dict(row)) for row in rows[:limit]]
        next_cursor = events[-1].id if len(rows) > limit else None
        return AuditPage(events=events, next_cursor=next_cursor, limit=limit)

    return read
