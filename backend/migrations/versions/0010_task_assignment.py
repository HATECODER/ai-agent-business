"""Tasks that move: assignee, due date and approved status/assignment updates."""

import sqlalchemy as sa
from alembic import op

revision = "0010_task_assignment"
down_revision = "0009_business_profile"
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

_OLD_ACTIONS = "action_type IN ('create_task', 'save_draft')"
_NEW_ACTIONS = "action_type IN ('create_task', 'save_draft', 'update_task')"


def upgrade() -> None:
    op.add_column("tasks", sa.Column("assignee", sa.String(80)))
    op.add_column("tasks", sa.Column("due_date", sa.Date()))
    op.add_column("tasks", sa.Column("completed_at", sa.DateTime(timezone=True)))
    op.add_column("tasks", sa.Column("updated_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_tasks_assignee", "tasks", "assignee IS NULL OR char_length(trim(assignee)) >= 2"
    )
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _NEW_ACTIONS)

    # Approved update_task proposals may change only these columns, never title or keys.
    op.execute(
        "CREATE POLICY tasks_runtime_update ON tasks FOR UPDATE TO bizpilot_runtime "
        f"USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"
    )
    op.execute(
        "GRANT UPDATE (status, assignee, due_date, completed_at, updated_at) "
        "ON tasks TO bizpilot_runtime"
    )


def downgrade() -> None:
    op.execute(
        "REVOKE UPDATE (status, assignee, due_date, completed_at, updated_at) "
        "ON tasks FROM bizpilot_runtime"
    )
    op.execute("DROP POLICY IF EXISTS tasks_runtime_update ON tasks")
    op.execute(
        "DELETE FROM action_executions WHERE (tenant_id, proposal_id) IN "
        "(SELECT tenant_id, id FROM action_proposals WHERE action_type = 'update_task')"
    )
    op.execute("DELETE FROM action_proposals WHERE action_type = 'update_task'")
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _OLD_ACTIONS)
    op.drop_constraint("ck_tasks_assignee", "tasks", type_="check")
    for column in ("updated_at", "completed_at", "due_date", "assignee"):
        op.drop_column("tasks", column)
