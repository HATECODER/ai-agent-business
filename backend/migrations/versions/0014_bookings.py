"""Bookings: a service list and customer appointments changed only through approved proposals."""

import sqlalchemy as sa
from alembic import op

revision = "0014_bookings"
down_revision = "0013_suppliers_purchase_drafts"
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
    "'set_workflow_rule', 'draft_purchase_order')"
)
_NEW_ACTIONS = (
    "action_type IN ('create_task', 'save_draft', 'update_task', 'adjust_stock', "
    "'set_workflow_rule', 'draft_purchase_order', 'book_appointment', 'change_appointment')"
)


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False,
                     server_default=sa.text("CURRENT_TIMESTAMP"))


def upgrade() -> None:
    op.create_table(
        "services",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("service_key", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("price_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("source_reference", sa.String(160)),
        sa.Column("source_version", sa.String(160)),
        _now("created_at"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_services_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "service_key", name="uq_services_tenant_key"),
        sa.CheckConstraint("char_length(trim(name)) >= 2", name="ck_services_name"),
        sa.CheckConstraint("duration_minutes BETWEEN 15 AND 480", name="ck_services_duration"),
        sa.CheckConstraint("price_minor >= 0", name="ck_services_price"),
    )
    op.create_table(
        "appointments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("appointment_key", sa.String(40), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid()),
        sa.Column("customer_name", sa.String(120), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="booked"),
        sa.Column("note", sa.String(200), nullable=False, server_default=""),
        sa.Column("proposal_id", sa.Uuid()),
        sa.Column("source_reference", sa.String(160)),
        _now("created_at"),
        _now("updated_at"),
        sa.ForeignKeyConstraint(["tenant_id", "service_id"], ["services.tenant_id", "services.id"],
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "customer_id"],
                                ["customers.tenant_id", "customers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "proposal_id"],
                                ["action_proposals.tenant_id", "action_proposals.id"],
                                ondelete="RESTRICT"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_appointments_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "appointment_key", name="uq_appointments_tenant_key"),
        sa.CheckConstraint("ends_at > starts_at", name="ck_appointments_time"),
        sa.CheckConstraint("status IN ('booked', 'completed', 'cancelled', 'no_show')",
                           name="ck_appointments_status"),
        sa.CheckConstraint("char_length(trim(customer_name)) >= 2",
                           name="ck_appointments_customer_name"),
    )
    op.create_index("ix_appointments_tenant_start", "appointments", ["tenant_id", "starts_at"])

    for table in ("services", "appointments"):
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"CREATE POLICY {table}_runtime_select ON {table} "
            f"FOR SELECT TO bizpilot_runtime USING ({_TENANT_CONTEXT})"
        )
    op.execute(
        "CREATE POLICY appointments_runtime_insert ON appointments "
        f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT})"
    )
    op.execute(
        "CREATE POLICY appointments_runtime_update ON appointments "
        f"FOR UPDATE TO bizpilot_runtime USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"
    )
    # The service list is read-only for the app. Appointments are inserted by an approved
    # booking; only their time and status can change afterwards (never customer or service).
    op.execute("GRANT SELECT ON services TO bizpilot_runtime")
    op.execute("GRANT SELECT, INSERT ON appointments TO bizpilot_runtime")
    op.execute("GRANT UPDATE (starts_at, ends_at, status, updated_at) ON appointments "
               "TO bizpilot_runtime")

    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _NEW_ACTIONS)


def downgrade() -> None:
    op.drop_index("ix_appointments_tenant_start", table_name="appointments")
    op.drop_table("appointments")
    op.drop_table("services")
    op.execute(
        "DELETE FROM action_executions WHERE (tenant_id, proposal_id) IN "
        "(SELECT tenant_id, id FROM action_proposals "
        "WHERE action_type IN ('book_appointment', 'change_appointment'))"
    )
    op.execute("DELETE FROM action_proposals "
               "WHERE action_type IN ('book_appointment', 'change_appointment')")
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _OLD_ACTIONS)
