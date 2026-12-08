"""People foundation: employees, attendance, leave requests and the shop's HR policy text.

No salary, national ID or bank details are stored. Staff records are read-only for
the app; leave becomes approved only through an owner/admin-approved proposal.
"""

import sqlalchemy as sa
from alembic import op

revision = "0017_people"
down_revision = "0016_record_payment"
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
    "'set_workflow_rule', 'draft_purchase_order', 'book_appointment', 'change_appointment', "
    "'record_payment')"
)
_NEW_ACTIONS = (
    "action_type IN ('create_task', 'save_draft', 'update_task', 'adjust_stock', "
    "'set_workflow_rule', 'draft_purchase_order', 'book_appointment', 'change_appointment', "
    "'record_payment', 'request_leave')"
)
_TABLES = ("employees", "attendance", "leave_requests", "hr_policies")


def upgrade() -> None:
    op.create_table(
        "employees",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("employee_key", sa.String(40), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("role_title", sa.String(80), nullable=False),
        sa.Column("phone", sa.String(40), nullable=False, server_default=""),
        sa.Column("joined_on", sa.Date(), nullable=False),
        sa.Column("annual_leave_days", sa.Integer(), nullable=False, server_default="14"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        # Optional link to the employee's own BizPilot login, for self-service balances.
        sa.Column("membership_id", sa.Uuid()),
        sa.Column("source_reference", sa.String(160)),
        sa.Column("source_version", sa.String(160)),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_employees_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "employee_key", name="uq_employees_tenant_key"),
        sa.UniqueConstraint("tenant_id", "membership_id", name="uq_employees_tenant_membership"),
        sa.CheckConstraint("char_length(trim(name)) >= 2", name="ck_employees_name"),
        sa.CheckConstraint("annual_leave_days BETWEEN 0 AND 60", name="ck_employees_leave_days"),
    )
    op.create_table(
        "attendance",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("check_in", sa.Time()),
        sa.Column("source_reference", sa.String(160)),
        sa.PrimaryKeyConstraint("tenant_id", "employee_id", "work_date", name="pk_attendance"),
        sa.ForeignKeyConstraint(["tenant_id", "employee_id"], ["employees.tenant_id", "employees.id"],
                                ondelete="CASCADE"),
        sa.CheckConstraint("status IN ('present', 'late', 'absent', 'leave')",
                           name="ck_attendance_status"),
    )
    op.create_table(
        "leave_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("request_key", sa.String(40), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("leave_type", sa.String(20), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="approved"),
        sa.Column("reason", sa.String(200), nullable=False, server_default=""),
        sa.Column("proposal_id", sa.Uuid()),
        sa.Column("decided_by_membership_id", sa.Uuid()),
        sa.Column("source_reference", sa.String(160)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["tenant_id", "employee_id"], ["employees.tenant_id", "employees.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "proposal_id"],
                                ["action_proposals.tenant_id", "action_proposals.id"],
                                ondelete="RESTRICT"),
        sa.UniqueConstraint("tenant_id", "request_key", name="uq_leave_requests_tenant_key"),
        sa.UniqueConstraint("tenant_id", "proposal_id", name="uq_leave_requests_tenant_proposal"),
        sa.CheckConstraint("leave_type IN ('annual', 'sick', 'unpaid')", name="ck_leave_type"),
        sa.CheckConstraint("status IN ('approved', 'cancelled')", name="ck_leave_status"),
        sa.CheckConstraint("end_date >= start_date AND days = end_date - start_date + 1 "
                           "AND days BETWEEN 1 AND 30", name="ck_leave_days"),
    )
    op.create_table(
        "hr_policies",
        sa.Column("tenant_id", sa.Uuid(), primary_key=True),
        sa.Column("policy_text", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.CheckConstraint("char_length(policy_text) BETWEEN 20 AND 6000", name="ck_hr_policy_len"),
    )
    for table in _TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"CREATE POLICY {table}_runtime_select ON {table} "
            f"FOR SELECT TO bizpilot_runtime USING ({_TENANT_CONTEXT})"
        )
    op.execute(
        "CREATE POLICY leave_requests_runtime_insert ON leave_requests "
        f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT})"
    )
    # Staff records, attendance and the policy are read-only for the app; approved leave is
    # insert-only (no edits or deletes).
    op.execute("GRANT SELECT ON employees, attendance, hr_policies TO bizpilot_runtime")
    op.execute("GRANT SELECT, INSERT ON leave_requests TO bizpilot_runtime")

    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _NEW_ACTIONS)


def downgrade() -> None:
    op.drop_table("hr_policies")
    op.drop_table("leave_requests")
    op.drop_table("attendance")
    op.drop_table("employees")
    op.execute(
        "DELETE FROM action_executions WHERE (tenant_id, proposal_id) IN "
        "(SELECT tenant_id, id FROM action_proposals WHERE action_type = 'request_leave')"
    )
    op.execute("DELETE FROM action_proposals WHERE action_type = 'request_leave'")
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _OLD_ACTIONS)
