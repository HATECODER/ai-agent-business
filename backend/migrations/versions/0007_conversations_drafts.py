"""Add member-private agent conversations and allow archiving drafts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_conversations"
down_revision = "0006_agent_actions"
branch_labels = None
depends_on = None

_TENANT_CONTEXT = """
tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
AND bizpilot_has_active_membership(
    NULLIF(current_setting('app.tenant_id', true), '')::uuid,
    NULLIF(current_setting('app.identity_id', true), '')::uuid,
    NULLIF(current_setting('app.membership_id', true), '')::uuid,
    NULLIF(current_setting('app.permission_version', true), '')::integer
)
"""
# Conversations are private to the member who started them.
_OWN_MEMBER = (
    _TENANT_CONTEXT
    + " AND membership_id = NULLIF(current_setting('app.membership_id', true), '')::uuid"
)


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.String(60), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "membership_id"],
            ["memberships.tenant_id", "memberships.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_conversations_tenant_id_id"),
    )
    op.create_index(
        "ix_conversations_member_agent_time", "conversations",
        ["tenant_id", "membership_id", "agent_id", "updated_at"],
    )
    op.create_table(
        "conversation_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "conversation_id"],
            ["conversations.tenant_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_messages_role"),
        sa.CheckConstraint("char_length(content) <= 8000", name="ck_messages_content_length"),
    )
    op.create_index(
        "ix_messages_conversation_time", "conversation_messages",
        ["tenant_id", "conversation_id", "created_at"],
    )

    for table in ("conversations", "conversation_messages"):
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"CREATE POLICY {table}_runtime_select ON {table} "
            f"FOR SELECT TO bizpilot_runtime USING ({_OWN_MEMBER})"
        )
        op.execute(
            f"CREATE POLICY {table}_runtime_insert ON {table} "
            f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_OWN_MEMBER})"
        )
    op.execute(
        f"CREATE POLICY conversations_runtime_update ON conversations "
        f"FOR UPDATE TO bizpilot_runtime USING ({_OWN_MEMBER}) WITH CHECK ({_OWN_MEMBER})"
    )
    op.execute("GRANT SELECT, INSERT ON conversations, conversation_messages TO bizpilot_runtime")
    op.execute("GRANT UPDATE (title, archived, updated_at) ON conversations TO bizpilot_runtime")

    # Drafts library: members may archive a draft but never edit its content.
    op.execute(
        f"CREATE POLICY drafts_runtime_update ON drafts "
        f"FOR UPDATE TO bizpilot_runtime USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"
    )
    op.execute("GRANT UPDATE (status) ON drafts TO bizpilot_runtime")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (status) ON drafts FROM bizpilot_runtime")
    op.execute("DROP POLICY IF EXISTS drafts_runtime_update ON drafts")
    for table in ("conversation_messages", "conversations"):
        for suffix in ("select", "insert", "update"):
            op.execute(f"DROP POLICY IF EXISTS {table}_runtime_{suffix} ON {table}")
        op.drop_table(table)
