"""Workflow rules: fixed rule templates per tenant that turn data into proposals on demand."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012_workflow_rules"
down_revision = "0011_stock_adjustments"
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

_OLD_ACTIONS = "action_type IN ('create_task', 'save_draft', 'update_task', 'adjust_stock')"
_NEW_ACTIONS = (
    "action_type IN ('create_task', 'save_draft', 'update_task', 'adjust_stock', "
    "'set_workflow_rule')"
)


def upgrade() -> None:
    op.create_table(
        "workflow_rules",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("rule_type", sa.String(40), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_run_summary", sa.String(300)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_by_membership_id", sa.Uuid()),
        sa.PrimaryKeyConstraint("tenant_id", "rule_type", name="pk_workflow_rules"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "rule_type IN ('low_stock_task', 'unpaid_reminder', 'inactive_winback')",
            name="ck_workflow_rule_type",
        ),
        sa.CheckConstraint("jsonb_typeof(params) = 'object'", name="ck_workflow_params"),
    )
    op.execute('ALTER TABLE "workflow_rules" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "workflow_rules" FORCE ROW LEVEL SECURITY')
    op.execute(
        "CREATE POLICY workflow_rules_runtime_select ON workflow_rules "
        f"FOR SELECT TO bizpilot_runtime USING ({_TENANT_CONTEXT})"
    )
    op.execute(
        "CREATE POLICY workflow_rules_runtime_insert ON workflow_rules "
        f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT})"
    )
    op.execute(
        "CREATE POLICY workflow_rules_runtime_update ON workflow_rules "
        f"FOR UPDATE TO bizpilot_runtime USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON workflow_rules TO bizpilot_runtime")

    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _NEW_ACTIONS)


def downgrade() -> None:
    op.execute(
        "DELETE FROM action_executions WHERE (tenant_id, proposal_id) IN "
        "(SELECT tenant_id, id FROM action_proposals WHERE action_type = 'set_workflow_rule')"
    )
    op.execute("DELETE FROM action_proposals WHERE action_type = 'set_workflow_rule'")
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _OLD_ACTIONS)
    for suffix in ("select", "insert", "update"):
        op.execute(f"DROP POLICY IF EXISTS workflow_rules_runtime_{suffix} ON workflow_rules")
    op.drop_table("workflow_rules")
