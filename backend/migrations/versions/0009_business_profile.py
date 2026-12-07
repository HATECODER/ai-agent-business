"""Add one business profile (brand voice and shop facts) per tenant."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009_business_profile"
down_revision = "0008_order_items"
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
    op.create_table(
        "business_profiles",
        sa.Column("tenant_id", sa.Uuid(), primary_key=True),
        sa.Column("shop_name", sa.String(80), nullable=False),
        sa.Column("tagline", sa.String(120), nullable=False, server_default=""),
        sa.Column("tone", sa.String(20), nullable=False, server_default="friendly"),
        sa.Column("draft_language", sa.String(20), nullable=False, server_default="match"),
        sa.Column("channels", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'[]'::jsonb")),
        sa.Column("delivery_info", sa.String(300), nullable=False, server_default=""),
        sa.Column("payment_methods", sa.String(200), nullable=False, server_default=""),
        sa.Column("return_policy", sa.String(300), nullable=False, server_default=""),
        sa.Column("contact_info", sa.String(150), nullable=False, server_default=""),
        sa.Column("hashtags", sa.String(150), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_by_membership_id", sa.Uuid()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.CheckConstraint("char_length(trim(shop_name)) >= 2", name="ck_profile_shop_name"),
        sa.CheckConstraint("tone IN ('friendly', 'professional', 'playful')", name="ck_profile_tone"),
        sa.CheckConstraint(
            "draft_language IN ('match', 'bangla', 'banglish', 'english')", name="ck_profile_language"
        ),
        sa.CheckConstraint("jsonb_typeof(channels) = 'array'", name="ck_profile_channels"),
    )
    op.execute('ALTER TABLE "business_profiles" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "business_profiles" FORCE ROW LEVEL SECURITY')
    op.execute(
        "CREATE POLICY business_profiles_runtime_select ON business_profiles "
        f"FOR SELECT TO bizpilot_runtime USING ({_TENANT_CONTEXT})"
    )
    op.execute(
        "CREATE POLICY business_profiles_runtime_insert ON business_profiles "
        f"FOR INSERT TO bizpilot_runtime WITH CHECK ({_TENANT_CONTEXT})"
    )
    op.execute(
        "CREATE POLICY business_profiles_runtime_update ON business_profiles "
        f"FOR UPDATE TO bizpilot_runtime USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON business_profiles TO bizpilot_runtime")


def downgrade() -> None:
    for suffix in ("select", "insert", "update"):
        op.execute(f"DROP POLICY IF EXISTS business_profiles_runtime_{suffix} ON business_profiles")
    op.drop_table("business_profiles")
