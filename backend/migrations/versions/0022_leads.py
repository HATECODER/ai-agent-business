"""Leads: people who showed interest, their status and an insert-only event history.

The score is never stored: ``backend/app/leads.py`` works it out from these rows. A lead's
status, assignee and follow-up date change only through an approved ``update_lead`` proposal.
"""

import sqlalchemy as sa
from alembic import op

revision = "0022_leads"
down_revision = "0021_workspaces"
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
_ACTIONS = ("create_task", "save_draft", "update_task", "adjust_stock", "set_workflow_rule",
            "draft_purchase_order", "book_appointment", "change_appointment", "record_payment",
            "request_leave", "apply_inventory_import")


def _allow_actions(actions: tuple[str, ...]) -> None:
    names = ", ".join(f"'{name}'" for name in actions)
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", f"action_type IN ({names})")


def _rls(table: str, *commands: str) -> None:
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
    for command in commands:
        clause = {"select": f"USING ({_TENANT_CONTEXT})",
                  "insert": f"WITH CHECK ({_TENANT_CONTEXT})",
                  "update": f"USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"}[command]
        op.execute(f"CREATE POLICY {table}_runtime_{command} ON {table} "
                   f"FOR {command.upper()} TO bizpilot_runtime {clause}")


def upgrade() -> None:
    now = sa.text("CURRENT_TIMESTAMP")
    op.create_table(
        "leads",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("lead_key", sa.String(40), nullable=False),
        sa.Column("customer_id", sa.Uuid()),
        sa.Column("display_name", sa.String(120), nullable=False),
        # The full number is returned only to members with leads.manage.
        sa.Column("phone", sa.String(11)),
        sa.Column("phone_last4", sa.String(4)),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="new"),
        sa.Column("interest", sa.String(200), nullable=False, server_default=""),
        sa.Column("expected_value_minor", sa.BigInteger()),
        sa.Column("owner_membership_id", sa.Uuid()),
        sa.Column("next_follow_up_on", sa.Date()),
        sa.Column("lost_reason", sa.String(200)),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "customer_id"], ["customers.tenant_id", "customers.id"],
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "owner_membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("tenant_id", "lead_key", name="uq_leads_tenant_key"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_leads_tenant_id_id"),
        sa.CheckConstraint("char_length(trim(display_name)) >= 2", name="ck_leads_name"),
        sa.CheckConstraint("(phone IS NULL AND phone_last4 IS NULL) OR "
                           "(phone ~ '^01[3-9][0-9]{8}$' AND phone_last4 = right(phone, 4))",
                           name="ck_leads_phone"),
        sa.CheckConstraint("source IN ('walk_in', 'phone', 'facebook', 'whatsapp', 'widget', 'import')",
                           name="ck_leads_source"),
        sa.CheckConstraint("status IN ('new', 'contacted', 'qualified', 'quoted', 'won', 'lost')",
                           name="ck_leads_status"),
        sa.CheckConstraint("expected_value_minor IS NULL OR expected_value_minor >= 0",
                           name="ck_leads_expected_value"),
    )
    op.create_index("ix_leads_tenant_status", "leads", ["tenant_id", "status", "updated_at"])
    op.create_index("ix_leads_tenant_phone", "leads", ["tenant_id", "phone"])
    op.create_table(
        "lead_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("lead_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("detail", sa.String(300), nullable=False, server_default=""),
        # True when the shop and the person actually talked; drives the contact score rules.
        sa.Column("is_contact", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("membership_id", sa.Uuid()),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.ForeignKeyConstraint(["tenant_id", "lead_id"], ["leads.tenant_id", "leads.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("kind IN ('created', 'updated', 'note', 'call', 'message')",
                           name="ck_lead_events_kind"),
    )
    op.create_index("ix_lead_events_lead_time", "lead_events", ["tenant_id", "lead_id", "occurred_at"])

    _rls("leads", "select", "insert", "update")
    op.execute("GRANT SELECT, INSERT ON leads TO bizpilot_runtime")
    op.execute("GRANT UPDATE (status, owner_membership_id, next_follow_up_on, lost_reason, record_version, "
               "updated_at) ON leads TO bizpilot_runtime")
    _rls("lead_events", "select", "insert")
    op.execute("GRANT SELECT, INSERT ON lead_events TO bizpilot_runtime")
    _allow_actions((*_ACTIONS, "update_lead"))


def downgrade() -> None:
    op.execute("DELETE FROM action_executions WHERE (tenant_id, proposal_id) IN "
               "(SELECT tenant_id, id FROM action_proposals WHERE action_type = 'update_lead')")
    op.execute("DELETE FROM action_proposals WHERE action_type = 'update_lead'")
    _allow_actions(_ACTIONS)
    op.drop_table("lead_events")
    op.drop_table("leads")
