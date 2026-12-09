"""Owner-approved inventory CSV apply.

Previews now keep their validated rows (``inventory_import_rows``), and an approved
``apply_inventory_import`` proposal writes them once (``inventory_import_applications``).
The app may insert products, variants and balances only as CSV-import rows
(``source_kind = 'csv_snapshot'`` with an ``import:`` reference), may change only a
balance's quantity and low-stock threshold, and still cannot change prices.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0019_import_apply"
down_revision = "0018_hiring"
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
_IMPORT_ROW = "source_kind = 'csv_snapshot' AND source_reference LIKE 'import:%'"
_OLD_ACTIONS = (
    "action_type IN ('create_task', 'save_draft', 'update_task', 'adjust_stock', "
    "'set_workflow_rule', 'draft_purchase_order', 'book_appointment', 'change_appointment', "
    "'record_payment', 'request_leave')"
)
_NEW_ACTIONS = (
    "action_type IN ('create_task', 'save_draft', 'update_task', 'adjust_stock', "
    "'set_workflow_rule', 'draft_purchase_order', 'book_appointment', 'change_appointment', "
    "'record_payment', 'request_leave', 'apply_inventory_import')"
)
_NEW_TABLES = ("inventory_import_rows", "inventory_import_applications")
_CREATED_BY_IMPORT = ("products", "product_variants", "inventory_balances")


def upgrade() -> None:
    op.create_table(
        "inventory_import_rows",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("preview_id", sa.Uuid(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("classification", sa.String(16), nullable=False),
        sa.Column("product_name", sa.String(200), nullable=False),
        sa.Column("variant_name", sa.String(200), nullable=False),
        sa.Column("sku", sa.String(120), nullable=False),
        sa.Column("location_code", sa.String(64), nullable=False),
        sa.Column("location_name", sa.String(160), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("low_stock_threshold", sa.BigInteger(), nullable=False),
        sa.Column("variant_options", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("base_price_minor", sa.BigInteger()),
        sa.Column("price_differs", sa.Boolean(), nullable=False, server_default=sa.false()),
        # The balance version seen at preview time; apply refuses if it moved.
        sa.Column("seen_record_version", sa.BigInteger()),
        sa.ForeignKeyConstraint(
            ["tenant_id", "preview_id"],
            ["inventory_import_previews.tenant_id", "inventory_import_previews.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("tenant_id", "preview_id", "row_number", name="uq_import_rows_row"),
        sa.CheckConstraint("classification IN ('new', 'change', 'conflict', 'unchanged')",
                           name="ck_import_rows_classification"),
        sa.CheckConstraint("row_number >= 2 AND quantity >= 0 AND low_stock_threshold >= 0",
                           name="ck_import_rows_numbers"),
        sa.CheckConstraint("base_price_minor IS NULL OR base_price_minor >= 0",
                           name="ck_import_rows_price"),
    )
    op.create_table(
        "inventory_import_applications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("preview_id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(
            ["tenant_id", "preview_id"],
            ["inventory_import_previews.tenant_id", "inventory_import_previews.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["tenant_id", "membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        # A preview is applied at most once.
        sa.UniqueConstraint("tenant_id", "preview_id", name="uq_import_applications_preview"),
    )
    for table in _NEW_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(f"CREATE POLICY {table}_runtime_select ON {table} "
                   f"FOR SELECT TO bizpilot_runtime USING ({_TENANT_CONTEXT})")
        op.execute(f"CREATE POLICY {table}_runtime_insert ON {table} "
                   f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT})")
    op.execute("GRANT SELECT, INSERT ON inventory_import_rows, inventory_import_applications "
               "TO bizpilot_runtime")

    # New catalogue rows only as CSV-import rows, never 'manual' ones.
    for table in _CREATED_BY_IMPORT:
        op.execute(f"CREATE POLICY {table}_runtime_import_insert ON {table} "
                   f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT} AND {_IMPORT_ROW})")
    op.execute("GRANT INSERT ON products, product_variants, inventory_balances TO bizpilot_runtime")
    # Thresholds join quantity as the only balance columns the app may change.
    op.execute("GRANT UPDATE (low_stock_threshold) ON inventory_balances TO bizpilot_runtime")

    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _NEW_ACTIONS)


def downgrade() -> None:
    op.execute(
        "DELETE FROM action_executions WHERE (tenant_id, proposal_id) IN "
        "(SELECT tenant_id, id FROM action_proposals WHERE action_type = 'apply_inventory_import')"
    )
    op.execute("DELETE FROM action_proposals WHERE action_type = 'apply_inventory_import'")
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _OLD_ACTIONS)
    op.execute("REVOKE UPDATE (low_stock_threshold) ON inventory_balances FROM bizpilot_runtime")
    op.execute("REVOKE INSERT ON products, product_variants, inventory_balances FROM bizpilot_runtime")
    for table in _CREATED_BY_IMPORT:
        op.execute(f"DROP POLICY IF EXISTS {table}_runtime_import_insert ON {table}")
    for table in reversed(_NEW_TABLES):
        op.drop_table(table)
