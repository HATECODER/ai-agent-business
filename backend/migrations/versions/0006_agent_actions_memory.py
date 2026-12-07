"""Add agent proposals, executions, drafts, and Business Memory interactions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006_agent_actions"
down_revision = "0005_demo_facts"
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

_NEW_TABLES = ("action_proposals", "action_executions", "drafts", "customer_interactions")


def _timestamp(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=None if nullable else sa.text("CURRENT_TIMESTAMP"),
    )


def upgrade() -> None:
    op.create_table(
        "action_proposals",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.String(60), nullable=False),
        sa.Column("action_type", sa.String(60), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text())),
        _timestamp("created_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        _timestamp("decided_at", nullable=True),
        sa.Column("decided_by_membership_id", sa.Uuid()),
        sa.ForeignKeyConstraint(
            ["tenant_id", "membership_id"],
            ["memberships.tenant_id", "memberships.id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_proposals_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_proposals_tenant_idempotency"),
        sa.CheckConstraint(
            "status IN ('pending', 'executing', 'succeeded', 'failed', 'rejected', 'expired')",
            name="ck_proposals_status",
        ),
        sa.CheckConstraint(
            "action_type IN ('create_task', 'save_draft')", name="ck_proposals_action_type"
        ),
    )
    op.create_index(
        "ix_proposals_tenant_status", "action_proposals", ["tenant_id", "status", "created_at"]
    )

    op.create_table(
        "action_executions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text())),
        _timestamp("started_at"),
        _timestamp("completed_at", nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id", "proposal_id"],
            ["action_proposals.tenant_id", "action_proposals.id"],
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_executions_tenant_idempotency"),
        sa.CheckConstraint(
            "status IN ('executing', 'succeeded', 'failed')", name="ck_executions_status"
        ),
    )

    op.create_table(
        "drafts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.String(60), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("channel", sa.String(40)),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        _timestamp("created_at"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "proposal_id"],
            ["action_proposals.tenant_id", "action_proposals.id"],
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "kind IN ('campaign', 'content', 'social_post', 'seo', 'ad', 'workflow', 'message')",
            name="ck_drafts_kind",
        ),
        sa.CheckConstraint("status IN ('draft', 'archived')", name="ck_drafts_status"),
        sa.CheckConstraint("char_length(body) <= 8000", name="ck_drafts_body_length"),
    )

    op.create_table(
        "customer_interactions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("interaction_key", sa.String(120), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("channel", sa.String(30), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("summary", sa.String(400), nullable=False),
        sa.Column("source_reference", sa.String(160), nullable=False),
        sa.Column("source_version", sa.String(160), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "customer_id"],
            ["customers.tenant_id", "customers.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "tenant_id", "interaction_key", name="uq_interactions_tenant_key"
        ),
        sa.CheckConstraint(
            "kind IN ('inquiry', 'quotation_request', 'complaint', 'purchase_note', 'follow_up')",
            name="ck_interactions_kind",
        ),
        sa.CheckConstraint(
            "channel IN ('facebook', 'whatsapp', 'instagram', 'phone', 'shop', 'website')",
            name="ck_interactions_channel",
        ),
    )
    op.create_index(
        "ix_interactions_tenant_customer_time",
        "customer_interactions",
        ["tenant_id", "customer_id", "occurred_at"],
    )

    for table in _NEW_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"CREATE POLICY {table}_runtime_select ON {table} "
            f"FOR SELECT TO bizpilot_runtime USING ({_TENANT_CONTEXT})"
        )
    for table in ("action_proposals", "action_executions", "drafts"):
        op.execute(
            f"CREATE POLICY {table}_runtime_insert ON {table} "
            f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT})"
        )
    for table in ("action_proposals", "action_executions"):
        op.execute(
            f"CREATE POLICY {table}_runtime_update ON {table} "
            f"FOR UPDATE TO bizpilot_runtime USING ({_TENANT_CONTEXT}) "
            f"WITH CHECK ({_TENANT_CONTEXT})"
        )
    # Approved create_task proposals insert a task; tasks stay otherwise read-only.
    op.execute(
        f"CREATE POLICY tasks_runtime_insert ON tasks "
        f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT})"
    )

    op.execute("GRANT SELECT, INSERT, UPDATE ON action_proposals, action_executions TO bizpilot_runtime")
    op.execute("GRANT SELECT, INSERT ON drafts TO bizpilot_runtime")
    op.execute("GRANT SELECT ON customer_interactions TO bizpilot_runtime")
    op.execute("GRANT INSERT ON tasks TO bizpilot_runtime")


def downgrade() -> None:
    op.execute("REVOKE INSERT ON tasks FROM bizpilot_runtime")
    op.execute("DROP POLICY IF EXISTS tasks_runtime_insert ON tasks")
    for table in ("customer_interactions", "drafts", "action_executions", "action_proposals"):
        for suffix in ("select", "insert", "update"):
            op.execute(f"DROP POLICY IF EXISTS {table}_runtime_{suffix} ON {table}")
        op.drop_table(table)
