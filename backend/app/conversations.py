"""Member-private agent conversations stored in PostgreSQL."""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.database import tenant_transaction

MAX_STORED_CHARS = 8000
HISTORY_TURNS = 12


class ConversationUnavailable(RuntimeError):
    """Conversation storage could not be reached; details stay server-side."""


class ConversationNotFound(LookupError):
    """No conversation with this id is visible to the current member."""


class ConversationSummary(BaseModel):
    id: UUID
    agent_id: str
    title: str
    updated_at: datetime


class StoredMessage(BaseModel):
    role: str
    content: str
    metadata: dict[str, Any]
    created_at: datetime


class ConversationDetail(ConversationSummary):
    messages: list[StoredMessage]


class ConversationStore(Protocol):
    def start(self, authority: TenantAuthority, agent_id: str, title: str) -> UUID: ...

    def history(self, authority: TenantAuthority, conversation_id: UUID,
                agent_id: str) -> list[dict[str, str]]: ...

    def append(self, authority: TenantAuthority, conversation_id: UUID,
               user_text: str, assistant_text: str, metadata: dict[str, Any]) -> None: ...

    def list(self, authority: TenantAuthority, agent_id: str) -> list[ConversationSummary]: ...

    def get(self, authority: TenantAuthority, conversation_id: UUID) -> ConversationDetail: ...


def conversation_title(message: str) -> str:
    title = " ".join(message.split())
    return title if len(title) <= 80 else title[:77] + "..."


@dataclass
class DatabaseConversationStore:
    engine: Engine

    def _run(self, authority: TenantAuthority, work):
        require_permission(authority, Permission.COPILOT_USE)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                return work(connection)
        except (ConversationNotFound, ValueError):
            raise
        except SQLAlchemyError as error:
            raise ConversationUnavailable("Conversation storage unavailable.") from error

    def start(self, authority: TenantAuthority, agent_id: str, title: str) -> UUID:
        conversation_id = uuid4()

        def work(connection):
            connection.execute(
                text("""
                    INSERT INTO conversations (id, tenant_id, membership_id, agent_id, title)
                    VALUES (:id, :t, :m, :agent, :title)
                """),
                {"id": conversation_id, "t": UUID(authority.tenant_id),
                 "m": UUID(authority.membership_id), "agent": agent_id,
                 "title": conversation_title(title)},
            )
            return conversation_id

        return self._run(authority, work)

    def history(self, authority: TenantAuthority, conversation_id: UUID,
                agent_id: str) -> list[dict[str, str]]:
        def work(connection):
            owner = connection.execute(
                text("SELECT agent_id FROM conversations WHERE tenant_id = :t AND id = :id"),
                {"t": UUID(authority.tenant_id), "id": conversation_id},
            ).scalar_one_or_none()
            if owner != agent_id:
                raise ConversationNotFound("Conversation not found.")
            rows = connection.execute(
                text("""
                    SELECT role, content FROM (
                        SELECT role, content, created_at, id FROM conversation_messages
                        WHERE tenant_id = :t AND conversation_id = :id
                        ORDER BY created_at DESC, role DESC LIMIT :n
                    ) recent ORDER BY created_at, role DESC
                """),
                {"t": UUID(authority.tenant_id), "id": conversation_id, "n": HISTORY_TURNS},
            ).mappings().all()
            return [{"role": r["role"], "content": r["content"]} for r in rows]

        return self._run(authority, work)

    def append(self, authority: TenantAuthority, conversation_id: UUID,
               user_text: str, assistant_text: str, metadata: dict[str, Any]) -> None:
        def work(connection):
            base = {"t": UUID(authority.tenant_id), "m": UUID(authority.membership_id),
                    "c": conversation_id}
            insert = text("""
                INSERT INTO conversation_messages
                    (id, tenant_id, membership_id, conversation_id, role, content, metadata, created_at)
                VALUES (:id, :t, :m, :c, :role, :content, CAST(:meta AS jsonb),
                        clock_timestamp())
            """)
            connection.execute(insert, {**base, "id": uuid4(), "role": "user",
                                        "content": user_text[:MAX_STORED_CHARS], "meta": "{}"})
            connection.execute(insert, {**base, "id": uuid4(), "role": "assistant",
                                        "content": assistant_text[:MAX_STORED_CHARS],
                                        "meta": json.dumps(metadata, ensure_ascii=False, default=str)})
            connection.execute(
                text("UPDATE conversations SET updated_at = clock_timestamp() "
                     "WHERE tenant_id = :t AND id = :c"),
                base,
            )

        self._run(authority, work)

    def list(self, authority: TenantAuthority, agent_id: str) -> list[ConversationSummary]:
        def work(connection):
            rows = connection.execute(
                text("""
                    SELECT id, agent_id, title, updated_at FROM conversations
                    WHERE tenant_id = :t AND agent_id = :agent AND NOT archived
                    ORDER BY updated_at DESC LIMIT 20
                """),
                {"t": UUID(authority.tenant_id), "agent": agent_id},
            ).mappings().all()
            return [ConversationSummary.model_validate(dict(r)) for r in rows]

        return self._run(authority, work)

    def get(self, authority: TenantAuthority, conversation_id: UUID) -> ConversationDetail:
        def work(connection):
            head = connection.execute(
                text("SELECT id, agent_id, title, updated_at FROM conversations "
                     "WHERE tenant_id = :t AND id = :id"),
                {"t": UUID(authority.tenant_id), "id": conversation_id},
            ).mappings().one_or_none()
            if head is None:
                raise ConversationNotFound("Conversation not found.")
            rows = connection.execute(
                text("""
                    SELECT role, content, metadata, created_at FROM conversation_messages
                    WHERE tenant_id = :t AND conversation_id = :id
                    ORDER BY created_at, role DESC LIMIT 200
                """),
                {"t": UUID(authority.tenant_id), "id": conversation_id},
            ).mappings().all()
            return ConversationDetail(**dict(head),
                                      messages=[StoredMessage.model_validate(dict(r)) for r in rows])

        return self._run(authority, work)
