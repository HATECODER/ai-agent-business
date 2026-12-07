"""Add tenant-isolated order line items for product-level sales."""

import sqlalchemy as sa
from alembic import op

revision = "0008_order_items"
down_revision = "0007_conversations"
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


def upgrade() -> None:
    op.create_unique_constraint("uq_orders_tenant_id_id", "orders", ["tenant_id", "id"])
    op.create_table(
        "order_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        # Variant link is optional so lines survive a renamed or removed product;
        # sku and product names are kept as sold.
        sa.Column("variant_id", sa.Uuid()),
        sa.Column("sku", sa.String(120), nullable=False),
        sa.Column("product_name", sa.String(200), nullable=False),
        sa.Column("variant_name", sa.String(200), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_minor", sa.BigInteger(), nullable=False),
        sa.Column("line_total_minor", sa.BigInteger(), nullable=False),
        sa.Column("source_reference", sa.String(160), nullable=False),
        sa.Column("source_version", sa.String(160), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "order_id"], ["orders.tenant_id", "orders.id"], ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "variant_id"],
            ["product_variants.tenant_id", "product_variants.id"],
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("tenant_id", "order_id", "line_no", name="uq_order_items_line"),
        sa.CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        sa.CheckConstraint("unit_price_minor >= 0", name="ck_order_items_price"),
        sa.CheckConstraint(
            "line_total_minor = quantity * unit_price_minor", name="ck_order_items_total"
        ),
    )
    op.create_index("ix_order_items_tenant_sku", "order_items", ["tenant_id", "sku"])
    op.execute('ALTER TABLE "order_items" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "order_items" FORCE ROW LEVEL SECURITY')
    op.execute(
        "CREATE POLICY order_items_runtime_select ON order_items "
        f"FOR SELECT TO bizpilot_runtime USING ({_TENANT_CONTEXT})"
    )
    op.execute("GRANT SELECT ON order_items TO bizpilot_runtime")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS order_items_runtime_select ON order_items")
    op.drop_table("order_items")
    op.drop_constraint("uq_orders_tenant_id_id", "orders", type_="unique")
