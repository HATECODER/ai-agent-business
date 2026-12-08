"""Owner-approved "record payment received": insert a payment and raise the order's amount received."""

import sqlalchemy as sa
from alembic import op

revision = "0016_record_payment"
down_revision = "0015_payments_costs"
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

_OLD_ACTIONS = (
    "action_type IN ('create_task', 'save_draft', 'update_task', 'adjust_stock', "
    "'set_workflow_rule', 'draft_purchase_order', 'book_appointment', 'change_appointment')"
)
_NEW_ACTIONS = (
    "action_type IN ('create_task', 'save_draft', 'update_task', 'adjust_stock', "
    "'set_workflow_rule', 'draft_purchase_order', 'book_appointment', 'change_appointment', "
    "'record_payment')"
)


def upgrade() -> None:
    op.add_column("payments", sa.Column("proposal_id", sa.Uuid()))
    op.add_column("payments", sa.Column("recorded_by_membership_id", sa.Uuid()))
    op.create_foreign_key("fk_payments_proposal", "payments", "action_proposals",
                          ["tenant_id", "proposal_id"], ["tenant_id", "id"], ondelete="RESTRICT")
    op.create_unique_constraint("uq_payments_tenant_proposal", "payments",
                                ["tenant_id", "proposal_id"])
    op.execute(
        "CREATE POLICY payments_runtime_insert ON payments "
        f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT})"
    )
    op.execute(
        "CREATE POLICY orders_runtime_update ON orders "
        f"FOR UPDATE TO bizpilot_runtime USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"
    )
    # Payments are append-only (no UPDATE or DELETE). On an order the app may change only
    # the amount received; ck_orders_amounts keeps it between 0 and the order total.
    op.execute("GRANT INSERT ON payments TO bizpilot_runtime")
    op.execute("GRANT UPDATE (amount_received_minor) ON orders TO bizpilot_runtime")

    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _NEW_ACTIONS)


def downgrade() -> None:
    op.execute("REVOKE UPDATE (amount_received_minor) ON orders FROM bizpilot_runtime")
    op.execute("REVOKE INSERT ON payments FROM bizpilot_runtime")
    op.execute("DROP POLICY orders_runtime_update ON orders")
    op.execute("DROP POLICY payments_runtime_insert ON payments")
    op.execute("DELETE FROM payments WHERE proposal_id IS NOT NULL")
    op.drop_constraint("uq_payments_tenant_proposal", "payments", type_="unique")
    op.drop_constraint("fk_payments_proposal", "payments", type_="foreignkey")
    op.drop_column("payments", "recorded_by_membership_id")
    op.drop_column("payments", "proposal_id")
    op.execute(
        "DELETE FROM action_executions WHERE (tenant_id, proposal_id) IN "
        "(SELECT tenant_id, id FROM action_proposals WHERE action_type = 'record_payment')"
    )
    op.execute("DELETE FROM action_proposals WHERE action_type = 'record_payment'")
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _OLD_ACTIONS)
