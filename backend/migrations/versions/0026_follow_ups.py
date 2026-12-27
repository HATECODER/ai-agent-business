"""Follow-ups: "Not today" on a suggested action, message drafts tied to a lead, and one draft per
person per day."""

import sqlalchemy as sa
from alembic import op

revision = "0026_follow_ups"
down_revision = "0025_handoffs"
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
_KINDS = ("campaign", "content", "social_post", "seo", "ad", "workflow", "message", "job_post")
_RULES = ("low_stock_task", "unpaid_reminder", "inactive_winback")


def _allow(table: str, constraint: str, column: str, values: tuple[str, ...]) -> None:
    op.drop_constraint(constraint, table, type_="check")
    op.create_check_constraint(constraint, table, f"{column} IN ({', '.join(repr(v) for v in values)})")


def upgrade() -> None:
    now = sa.text("CURRENT_TIMESTAMP")
    op.create_table(
        "follow_up_dismissals",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        # A lead key, a customer key, or a ticket key when the visitor left no details.
        sa.Column("subject_key", sa.String(120), nullable=False),
        sa.Column("priority", sa.SmallInteger(), nullable=False),
        sa.Column("dismissed_until", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False, server_default=""),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.PrimaryKeyConstraint("tenant_id", "subject_key"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "membership_id"], ["memberships.tenant_id", "memberships.id"],
                                ondelete="RESTRICT"),
        sa.CheckConstraint("priority BETWEEN 1 AND 3", name="ck_follow_up_dismissals_priority"),
    )
    op.execute('ALTER TABLE "follow_up_dismissals" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "follow_up_dismissals" FORCE ROW LEVEL SECURITY')
    for command, clause in (("select", f"USING ({_TENANT_CONTEXT})"), ("insert", f"WITH CHECK ({_TENANT_CONTEXT})"),
                            ("update", f"USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})")):
        op.execute(f"CREATE POLICY follow_up_dismissals_runtime_{command} ON follow_up_dismissals "
                   f"FOR {command.upper()} TO bizpilot_runtime {clause}")
    op.execute("GRANT SELECT, INSERT, UPDATE ON follow_up_dismissals TO bizpilot_runtime")

    op.add_column("drafts", sa.Column("lead_id", sa.Uuid()))
    op.create_foreign_key("fk_drafts_lead", "drafts", "leads", ["tenant_id", "lead_id"], ["tenant_id", "id"],
                          ondelete="RESTRICT")
    op.create_index("ix_drafts_lead", "drafts", ["tenant_id", "lead_id"],
                    postgresql_where=sa.text("lead_id IS NOT NULL"))
    # The customer a lead belongs to, or the lead: two routes to one person share one draft a day.
    op.add_column("action_proposals", sa.Column("follow_up_person", sa.String(120)))
    op.create_index("uq_proposals_follow_up", "action_proposals",
                    ["tenant_id", "follow_up_person", sa.text("(payload->>'follow_up_on')")], unique=True,
                    postgresql_where=sa.text("follow_up_person IS NOT NULL AND status IN ('pending', 'succeeded')"))
    _allow("drafts", "ck_drafts_kind", "kind", (*_KINDS, "follow_up"))
    _allow("workflow_rules", "ck_workflow_rule_type", "rule_type", (*_RULES, "daily_follow_ups"))


def downgrade() -> None:
    # A follow-up is a customer message, so it stays readable as one.
    op.execute("ALTER TABLE drafts NO FORCE ROW LEVEL SECURITY")
    op.execute("UPDATE drafts SET kind = 'message' WHERE kind = 'follow_up'")
    op.execute("ALTER TABLE drafts FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE workflow_rules NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM workflow_rules WHERE rule_type = 'daily_follow_ups'")
    op.execute("ALTER TABLE workflow_rules FORCE ROW LEVEL SECURITY")
    _allow("workflow_rules", "ck_workflow_rule_type", "rule_type", _RULES)
    _allow("drafts", "ck_drafts_kind", "kind", _KINDS)
    op.drop_index("uq_proposals_follow_up", table_name="action_proposals")
    op.drop_column("action_proposals", "follow_up_person")
    op.drop_index("ix_drafts_lead", table_name="drafts")
    op.drop_constraint("fk_drafts_lead", "drafts", type_="foreignkey")
    op.drop_column("drafts", "lead_id")
    op.drop_table("follow_up_dismissals")
