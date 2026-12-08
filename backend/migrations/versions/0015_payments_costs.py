"""Payment events (dated cash in) and a cost price per variant for gross profit."""

import sqlalchemy as sa
from alembic import op

revision = "0015_payments_costs"
down_revision = "0014_bookings"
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
    # Read through the existing table-level SELECT grant; the app never writes it.
    op.add_column("product_variants", sa.Column("cost_price_minor", sa.BigInteger()))
    op.create_check_constraint("ck_product_variants_cost", "product_variants",
                               "cost_price_minor IS NULL OR cost_price_minor > 0")
    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("payment_key", sa.String(40), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("source_reference", sa.String(160), nullable=False),
        sa.Column("source_version", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "order_id"], ["orders.tenant_id", "orders.id"],
                                ondelete="RESTRICT"),
        sa.UniqueConstraint("tenant_id", "payment_key", name="uq_payments_tenant_key"),
        sa.CheckConstraint("amount_minor > 0", name="ck_payments_amount"),
        sa.CheckConstraint("method IN ('cash', 'bkash', 'nagad', 'card', 'bank', 'other')",
                           name="ck_payments_method"),
    )
    op.create_index("ix_payments_tenant_paid_on", "payments", ["tenant_id", "paid_on"])
    op.execute('ALTER TABLE "payments" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "payments" FORCE ROW LEVEL SECURITY')
    op.execute(
        "CREATE POLICY payments_runtime_select ON payments "
        f"FOR SELECT TO bizpilot_runtime USING ({_TENANT_CONTEXT})"
    )
    # Payments are imported facts: the app reads them and never records or changes money.
    op.execute("GRANT SELECT ON payments TO bizpilot_runtime")


def downgrade() -> None:
    op.drop_index("ix_payments_tenant_paid_on", table_name="payments")
    op.drop_table("payments")
    op.drop_constraint("ck_product_variants_cost", "product_variants", type_="check")
    op.drop_column("product_variants", "cost_price_minor")
