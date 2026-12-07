"""Approved stock adjustments: update a balance and append an inventory movement."""

from alembic import op

revision = "0011_stock_adjustments"
down_revision = "0010_task_assignment"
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

_OLD_ACTIONS = "action_type IN ('create_task', 'save_draft', 'update_task')"
_NEW_ACTIONS = "action_type IN ('create_task', 'save_draft', 'update_task', 'adjust_stock')"


def upgrade() -> None:
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _NEW_ACTIONS)

    # Balances change only through an approved adjust_stock proposal: quantity and
    # version columns only. Movements are append-only (no UPDATE or DELETE grant).
    op.execute(
        "CREATE POLICY inventory_balances_runtime_update ON inventory_balances "
        f"FOR UPDATE TO bizpilot_runtime USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"
    )
    op.execute(
        "GRANT UPDATE (quantity, record_version, updated_at) ON inventory_balances "
        "TO bizpilot_runtime"
    )
    op.execute(
        "CREATE POLICY inventory_movements_runtime_insert ON inventory_movements "
        f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT})"
    )
    op.execute("GRANT INSERT ON inventory_movements TO bizpilot_runtime")


def downgrade() -> None:
    op.execute("REVOKE INSERT ON inventory_movements FROM bizpilot_runtime")
    op.execute("DROP POLICY IF EXISTS inventory_movements_runtime_insert ON inventory_movements")
    op.execute(
        "REVOKE UPDATE (quantity, record_version, updated_at) ON inventory_balances "
        "FROM bizpilot_runtime"
    )
    op.execute("DROP POLICY IF EXISTS inventory_balances_runtime_update ON inventory_balances")
    op.execute(
        "DELETE FROM action_executions WHERE (tenant_id, proposal_id) IN "
        "(SELECT tenant_id, id FROM action_proposals WHERE action_type = 'adjust_stock')"
    )
    op.execute("DELETE FROM action_proposals WHERE action_type = 'adjust_stock'")
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _OLD_ACTIONS)
