"""Suppliers, supplier-product costs and purchase-order drafts (never sent or paid)."""

import sqlalchemy as sa
from alembic import op

revision = "0013_suppliers_purchase_drafts"
down_revision = "0012_workflow_rules"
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
    "'set_workflow_rule')"
)
_NEW_ACTIONS = (
    "action_type IN ('create_task', 'save_draft', 'update_task', 'adjust_stock', "
    "'set_workflow_rule', 'draft_purchase_order')"
)
_TABLES = ("suppliers", "supplier_products", "purchase_order_drafts", "purchase_order_draft_lines")


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False,
                     server_default=sa.text("CURRENT_TIMESTAMP"))


def upgrade() -> None:
    op.create_table(
        "suppliers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_key", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("phone", sa.String(40), nullable=False, server_default=""),
        sa.Column("lead_time_days", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("payment_terms", sa.String(120), nullable=False, server_default=""),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("source_reference", sa.String(160)),
        sa.Column("source_version", sa.String(160)),
        _now("created_at"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_suppliers_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "supplier_key", name="uq_suppliers_tenant_key"),
        sa.CheckConstraint("char_length(trim(name)) >= 2", name="ck_suppliers_name"),
        sa.CheckConstraint("lead_time_days BETWEEN 0 AND 120", name="ck_suppliers_lead_time"),
    )
    op.create_table(
        "supplier_products",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("variant_id", sa.Uuid(), nullable=False),
        sa.Column("unit_cost_minor", sa.BigInteger(), nullable=False),
        sa.Column("min_order_qty", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("preferred", sa.Boolean(), nullable=False, server_default=sa.false()),
        _now("updated_at"),
        sa.PrimaryKeyConstraint("tenant_id", "supplier_id", "variant_id", name="pk_supplier_products"),
        sa.ForeignKeyConstraint(["tenant_id", "supplier_id"], ["suppliers.tenant_id", "suppliers.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "variant_id"],
                                ["product_variants.tenant_id", "product_variants.id"],
                                ondelete="CASCADE"),
        sa.CheckConstraint("unit_cost_minor > 0", name="ck_supplier_products_cost"),
        sa.CheckConstraint("min_order_qty BETWEEN 1 AND 10000", name="ck_supplier_products_moq"),
    )
    op.create_index("uq_supplier_products_preferred", "supplier_products",
                    ["tenant_id", "variant_id"], unique=True,
                    postgresql_where=sa.text("preferred"))
    op.create_table(
        "purchase_order_drafts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("po_key", sa.String(40), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("note", sa.String(200), nullable=False, server_default=""),
        sa.Column("total_minor", sa.BigInteger(), nullable=False),
        sa.Column("created_by_membership_id", sa.Uuid(), nullable=False),
        _now("created_at"),
        sa.ForeignKeyConstraint(["tenant_id", "supplier_id"], ["suppliers.tenant_id", "suppliers.id"],
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "proposal_id"],
                                ["action_proposals.tenant_id", "action_proposals.id"],
                                ondelete="RESTRICT"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_po_drafts_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "po_key", name="uq_po_drafts_tenant_key"),
        sa.UniqueConstraint("tenant_id", "proposal_id", name="uq_po_drafts_tenant_proposal"),
        sa.CheckConstraint("status IN ('draft', 'archived')", name="ck_po_drafts_status"),
        sa.CheckConstraint("total_minor > 0", name="ck_po_drafts_total"),
    )
    op.create_table(
        "purchase_order_draft_lines",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("po_id", sa.Uuid(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("variant_id", sa.Uuid(), nullable=False),
        sa.Column("sku", sa.String(120), nullable=False),
        sa.Column("product_name", sa.String(240), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_cost_minor", sa.BigInteger(), nullable=False),
        sa.Column("line_total_minor", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "po_id", "line_no", name="pk_po_draft_lines"),
        sa.ForeignKeyConstraint(["tenant_id", "po_id"],
                                ["purchase_order_drafts.tenant_id", "purchase_order_drafts.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "variant_id"],
                                ["product_variants.tenant_id", "product_variants.id"],
                                ondelete="RESTRICT"),
        sa.CheckConstraint("quantity BETWEEN 1 AND 10000", name="ck_po_lines_quantity"),
        sa.CheckConstraint("unit_cost_minor > 0", name="ck_po_lines_cost"),
        sa.CheckConstraint("line_total_minor = quantity * unit_cost_minor", name="ck_po_lines_total"),
    )
    for table in _TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"CREATE POLICY {table}_runtime_select ON {table} "
            f"FOR SELECT TO bizpilot_runtime USING ({_TENANT_CONTEXT})"
        )
    for table in ("purchase_order_drafts", "purchase_order_draft_lines"):
        op.execute(
            f"CREATE POLICY {table}_runtime_insert ON {table} "
            f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT})"
        )
    op.execute(
        "CREATE POLICY purchase_order_drafts_runtime_update ON purchase_order_drafts "
        f"FOR UPDATE TO bizpilot_runtime USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"
    )
    # Supplier data and costs are read-only for the app; drafts are insert-only except archive.
    op.execute("GRANT SELECT ON suppliers, supplier_products TO bizpilot_runtime")
    op.execute("GRANT SELECT, INSERT ON purchase_order_drafts, purchase_order_draft_lines "
               "TO bizpilot_runtime")
    op.execute("GRANT UPDATE (status) ON purchase_order_drafts TO bizpilot_runtime")

    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _NEW_ACTIONS)


def downgrade() -> None:
    op.drop_table("purchase_order_draft_lines")
    op.drop_table("purchase_order_drafts")
    op.execute(
        "DELETE FROM action_executions WHERE (tenant_id, proposal_id) IN "
        "(SELECT tenant_id, id FROM action_proposals WHERE action_type = 'draft_purchase_order')"
    )
    op.execute("DELETE FROM action_proposals WHERE action_type = 'draft_purchase_order'")
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", _OLD_ACTIONS)
    op.drop_index("uq_supplier_products_preferred", table_name="supplier_products")
    op.drop_table("supplier_products")
    op.drop_table("suppliers")
