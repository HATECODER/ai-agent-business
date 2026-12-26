"""Drafts library: approved agent drafts the owner can copy or archive (never publish)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.database import tenant_transaction

DRAFT_KINDS = ("campaign", "content", "social_post", "seo", "ad", "workflow", "message",
               "job_post", "follow_up")


class DraftsUnavailable(RuntimeError):
    """Draft storage could not be reached."""


class DraftNotFound(LookupError):
    """The draft does not exist in this workspace."""


class Draft(BaseModel):
    id: UUID
    agent_id: str
    kind: str
    title: str
    body: str
    channel: str | None
    status: str
    created_at: datetime


class DraftStore(Protocol):
    def list(self, authority: TenantAuthority, kind: str | None, include_archived: bool) -> list[Draft]: ...

    def archive(self, authority: TenantAuthority, draft_id: UUID) -> Draft: ...


@dataclass
class DatabaseDraftStore:
    engine: Engine

    def list(self, authority: TenantAuthority, kind: str | None,
             include_archived: bool) -> list[Draft]:
        require_permission(authority, Permission.CAMPAIGNS_READ)
        if kind is not None and kind not in DRAFT_KINDS:
            raise ValueError("Unknown draft kind.")
        try:
            with tenant_transaction(self.engine, authority) as connection:
                rows = connection.execute(
                    text("""
                        SELECT id, agent_id, kind, title, body, channel, status, created_at
                        FROM drafts
                        WHERE tenant_id = :t
                          AND (CAST(:kind AS text) IS NULL OR kind = CAST(:kind AS text))
                          AND (:include_archived OR status = 'draft')
                        ORDER BY created_at DESC LIMIT 100
                    """),
                    {"t": UUID(authority.tenant_id), "kind": kind,
                     "include_archived": include_archived},
                ).mappings().all()
        except SQLAlchemyError as error:
            raise DraftsUnavailable("Drafts unavailable.") from error
        return [Draft.model_validate(dict(r)) for r in rows]

    def archive(self, authority: TenantAuthority, draft_id: UUID) -> Draft:
        require_permission(authority, Permission.CAMPAIGNS_DRAFT)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                row = connection.execute(
                    text("""
                        UPDATE drafts SET status = 'archived'
                        WHERE tenant_id = :t AND id = :id
                        RETURNING id, agent_id, kind, title, body, channel, status, created_at
                    """),
                    {"t": UUID(authority.tenant_id), "id": draft_id},
                ).mappings().one_or_none()
        except SQLAlchemyError as error:
            raise DraftsUnavailable("Drafts unavailable.") from error
        if row is None:
            raise DraftNotFound("Draft not found.")
        return Draft.model_validate(dict(row))
