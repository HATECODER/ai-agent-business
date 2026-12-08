"""Hiring support: job openings, applicants (work facts only) and a job_post draft kind.

Applicants hold no age, gender, religion, marital status, photo or ID. Both tables
are read-only for the app: BizPilot summarizes and drafts, it never decides hiring.
"""

import sqlalchemy as sa
from alembic import op

revision = "0018_hiring"
down_revision = "0017_people"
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
_OLD_KINDS = "kind IN ('campaign', 'content', 'social_post', 'seo', 'ad', 'workflow', 'message')"
_NEW_KINDS = ("kind IN ('campaign', 'content', 'social_post', 'seo', 'ad', 'workflow', 'message', "
              "'job_post')")


def upgrade() -> None:
    op.create_table(
        "job_openings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("opening_key", sa.String(40), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("employment_type", sa.String(20), nullable=False),
        sa.Column("location", sa.String(120), nullable=False, server_default=""),
        sa.Column("duties", sa.String(600), nullable=False, server_default=""),
        sa.Column("requirements", sa.String(400), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("opened_on", sa.Date(), nullable=False),
        sa.Column("source_reference", sa.String(160)),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_job_openings_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "opening_key", name="uq_job_openings_tenant_key"),
        sa.CheckConstraint("employment_type IN ('full_time', 'part_time', 'contract')",
                           name="ck_job_openings_type"),
        sa.CheckConstraint("status IN ('open', 'closed')", name="ck_job_openings_status"),
    )
    op.create_table(
        "applicants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("applicant_key", sa.String(40), nullable=False),
        sa.Column("opening_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("phone", sa.String(40), nullable=False, server_default=""),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("applied_on", sa.Date(), nullable=False),
        sa.Column("stage", sa.String(20), nullable=False, server_default="new"),
        sa.Column("experience_years", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skills", sa.String(300), nullable=False, server_default=""),
        sa.Column("notes", sa.String(400), nullable=False, server_default=""),
        sa.Column("source_reference", sa.String(160)),
        sa.ForeignKeyConstraint(["tenant_id", "opening_id"],
                                ["job_openings.tenant_id", "job_openings.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "applicant_key", name="uq_applicants_tenant_key"),
        sa.CheckConstraint("source IN ('facebook', 'referral', 'walk_in', 'job_site', 'other')",
                           name="ck_applicants_source"),
        sa.CheckConstraint("stage IN ('new', 'screening', 'interview', 'offer', 'hired', "
                           "'not_selected', 'withdrawn')", name="ck_applicants_stage"),
        sa.CheckConstraint("experience_years BETWEEN 0 AND 50", name="ck_applicants_experience"),
    )
    for table in ("job_openings", "applicants"):
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"CREATE POLICY {table}_runtime_select ON {table} "
            f"FOR SELECT TO bizpilot_runtime USING ({_TENANT_CONTEXT})"
        )
    op.execute("GRANT SELECT ON job_openings, applicants TO bizpilot_runtime")

    op.drop_constraint("ck_drafts_kind", "drafts", type_="check")
    op.create_check_constraint("ck_drafts_kind", "drafts", _NEW_KINDS)


def downgrade() -> None:
    op.drop_table("applicants")
    op.drop_table("job_openings")
    op.execute("DELETE FROM drafts WHERE kind = 'job_post'")
    op.drop_constraint("ck_drafts_kind", "drafts", type_="check")
    op.create_check_constraint("ck_drafts_kind", "drafts", _OLD_KINDS)
