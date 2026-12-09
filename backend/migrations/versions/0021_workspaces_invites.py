"""Self-service workspaces and staff invites.

A signed-in identity with a verified email may create one workspace (it becomes its
owner) and accept invitation links. Both run as SECURITY DEFINER functions callable
only by the authenticator role, like ``bizpilot_resolve_membership``. Owners and admins
manage members through the runtime role: column grants allow only role, status and
permission version changes, and each change bumps the permission version so the
member's next request is checked against the new role.
"""

import sqlalchemy as sa
from alembic import op

revision = "0021_workspaces"
down_revision = "0020_pay_page"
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
_ROLES = "('owner', 'admin', 'operations', 'growth', 'finance_viewer', 'viewer')"

_LIST_WORKSPACES = """
CREATE OR REPLACE FUNCTION bizpilot_list_workspaces(
    auth_issuer text, auth_subject text, token_issued_at timestamptz
) RETURNS TABLE (workspace_id uuid, workspace_name text, member_role text)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT tenant.id, tenant.display_name::text, membership.role::text
    FROM public.identities AS identity
    JOIN public.memberships AS membership ON membership.identity_id = identity.id
    JOIN public.tenants AS tenant ON tenant.id = membership.tenant_id
    WHERE identity.issuer = auth_issuer
      AND identity.subject = auth_subject
      AND identity.status = 'active'
      AND (identity.tokens_valid_after IS NULL OR token_issued_at >= identity.tokens_valid_after)
      AND membership.status = 'active'
      AND tenant.status = 'active'
    ORDER BY tenant.display_name, tenant.id
    LIMIT 50
$$
"""

# Returns created, exists (the identity already made one; replay-safe), invalid or denied.
_CREATE_WORKSPACE = r"""
CREATE OR REPLACE FUNCTION bizpilot_create_workspace(
    auth_issuer text, auth_subject text, verified_email text, requested_name text
) RETURNS TABLE (outcome text, workspace_id uuid)
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    clean_name text := btrim(regexp_replace(COALESCE(requested_name, ''), '\s+', ' ', 'g'));
    clean_email text := lower(btrim(COALESCE(verified_email, '')));
    ident uuid;
    earlier uuid;
    new_tenant uuid := gen_random_uuid();
    new_member uuid := gen_random_uuid();
BEGIN
    IF char_length(clean_name) NOT BETWEEN 2 AND 80 OR clean_name ~ '[<>[:cntrl:]]'
       OR char_length(clean_email) NOT BETWEEN 3 AND 254 OR clean_email !~ '^[^@[:space:]]+@[^@[:space:]]+$' THEN
        RETURN QUERY SELECT 'invalid'::text, NULL::uuid;
        RETURN;
    END IF;
    INSERT INTO public.identities (id, issuer, subject, display_name)
    VALUES (gen_random_uuid(), auth_issuer, auth_subject, left(clean_email, 160))
    ON CONFLICT (issuer, subject) DO NOTHING;
    SELECT i.id INTO ident FROM public.identities AS i
     WHERE i.issuer = auth_issuer AND i.subject = auth_subject AND i.status = 'active'
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'denied'::text, NULL::uuid;
        RETURN;
    END IF;
    SELECT s.tenant_id INTO earlier FROM public.workspace_signups AS s WHERE s.identity_id = ident;
    IF FOUND THEN
        RETURN QUERY SELECT 'exists'::text, earlier;
        RETURN;
    END IF;
    INSERT INTO public.tenants (id, slug, display_name)
    VALUES (new_tenant, 'ws-' || replace(new_tenant::text, '-', ''), clean_name);
    INSERT INTO public.memberships (id, tenant_id, identity_id, role, email)
    VALUES (new_member, new_tenant, ident, 'owner', clean_email);
    INSERT INTO public.locations (id, tenant_id, code, name)
    VALUES (gen_random_uuid(), new_tenant, 'MAIN', 'Main shop');
    INSERT INTO public.workspace_signups (identity_id, tenant_id) VALUES (ident, new_tenant);
    INSERT INTO public.audit_events (id, tenant_id, membership_id, identity_id, event_type,
        target_type, target_id, outcome, correlation_id)
    VALUES (gen_random_uuid(), new_tenant, new_member, ident, 'workspace.created', 'tenant',
        new_tenant::text, 'succeeded', 'signup');
    RETURN QUERY SELECT 'created'::text, new_tenant;
END;
$$
"""

# Returns accepted, not_found, used, expired, wrong_email or denied.
_ACCEPT_INVITATION = """
CREATE OR REPLACE FUNCTION bizpilot_accept_invitation(
    auth_issuer text, auth_subject text, verified_email text, invite_token_hash text
) RETURNS TABLE (outcome text, workspace_id uuid, workspace_name text)
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    invite record;
    ident uuid;
    member uuid;
    clean_email text := lower(btrim(COALESCE(verified_email, '')));
BEGIN
    SELECT inv.id, inv.tenant_id, inv.email, inv.role, inv.status, inv.expires_at,
           t.display_name::text AS tenant_name
      INTO invite
      FROM public.workspace_invitations AS inv
      JOIN public.tenants AS t ON t.id = inv.tenant_id
     WHERE inv.token_hash = invite_token_hash AND t.status = 'active'
     FOR UPDATE OF inv;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'not_found'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;
    IF invite.status <> 'pending' THEN
        RETURN QUERY SELECT 'used'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;
    IF invite.expires_at <= CURRENT_TIMESTAMP THEN
        RETURN QUERY SELECT 'expired'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;
    IF clean_email = '' OR clean_email <> invite.email THEN
        RETURN QUERY SELECT 'wrong_email'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;
    INSERT INTO public.identities (id, issuer, subject, display_name)
    VALUES (gen_random_uuid(), auth_issuer, auth_subject, left(clean_email, 160))
    ON CONFLICT (issuer, subject) DO NOTHING;
    SELECT i.id INTO ident FROM public.identities AS i
     WHERE i.issuer = auth_issuer AND i.subject = auth_subject AND i.status = 'active';
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'denied'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;
    SELECT m.id INTO member FROM public.memberships AS m
     WHERE m.tenant_id = invite.tenant_id AND m.identity_id = ident
     FOR UPDATE;
    IF FOUND THEN
        -- An existing (even revoked) member gets the invited role; old sessions stop working.
        UPDATE public.memberships AS m
           SET role = invite.role, status = 'active', email = clean_email,
               permission_version = m.permission_version + 1, updated_at = CURRENT_TIMESTAMP
         WHERE m.id = member;
    ELSE
        member := gen_random_uuid();
        INSERT INTO public.memberships (id, tenant_id, identity_id, role, email)
        VALUES (member, invite.tenant_id, ident, invite.role, clean_email);
    END IF;
    UPDATE public.workspace_invitations AS inv
       SET status = 'accepted', accepted_at = CURRENT_TIMESTAMP, accepted_membership_id = member
     WHERE inv.id = invite.id;
    INSERT INTO public.audit_events (id, tenant_id, membership_id, identity_id, event_type,
        target_type, target_id, outcome, correlation_id)
    VALUES (gen_random_uuid(), invite.tenant_id, member, ident, 'invitation.accepted',
        'invitation', invite.id::text, 'succeeded', 'invite');
    RETURN QUERY SELECT 'accepted'::text, invite.tenant_id, invite.tenant_name;
END;
$$
"""

_FUNCTIONS = (
    "bizpilot_list_workspaces(text, text, timestamptz)",
    "bizpilot_create_workspace(text, text, text, text)",
    "bizpilot_accept_invitation(text, text, text, text)",
)
# The definer functions run as this migration's role. These tables force RLS, which
# binds the owner too, so the owner gets explicit policies; runtime gains nothing.
_OWNER_POLICIES = {
    "audit_events": "FOR INSERT TO CURRENT_USER WITH CHECK (true)",
    "locations": "FOR INSERT TO CURRENT_USER WITH CHECK (true)",
    "workspace_invitations": "TO CURRENT_USER USING (true) WITH CHECK (true)",
    "workspace_signups": "TO CURRENT_USER USING (true) WITH CHECK (true)",
}


def upgrade() -> None:
    op.add_column("memberships", sa.Column("email", sa.String(254)))
    op.create_table(
        "workspace_signups",
        sa.Column("identity_id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["identity_id"], ["identities.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
    )
    op.create_table(
        "workspace_invitations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        # SHA-256 of the 128-bit token; the token itself is never stored.
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("invited_by_membership_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("accepted_membership_id", sa.Uuid()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "invited_by_membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("token_hash", name="uq_workspace_invitations_token_hash"),
        sa.CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="ck_workspace_invitations_hash"),
        sa.CheckConstraint(f"role IN {_ROLES}", name="ck_workspace_invitations_role"),
        sa.CheckConstraint("status IN ('pending', 'accepted', 'revoked')", name="ck_workspace_invitations_status"),
        sa.CheckConstraint("email = lower(email) AND email LIKE '%_@_%'", name="ck_workspace_invitations_email"),
        sa.CheckConstraint("expires_at > created_at", name="ck_workspace_invitations_expiry"),
    )
    op.create_index("ix_workspace_invitations_tenant_status", "workspace_invitations",
                    ["tenant_id", "status", "created_at"])

    for table in ("workspace_signups", "workspace_invitations"):
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
    for command, clause in (("select", f"USING ({_TENANT_CONTEXT})"),
                            ("insert", f"WITH CHECK ({_TENANT_CONTEXT})"),
                            ("update", f"USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})")):
        op.execute(f"CREATE POLICY workspace_invitations_runtime_{command} ON workspace_invitations "
                   f"FOR {command.upper()} TO bizpilot_runtime {clause}")
    op.execute("GRANT SELECT, INSERT ON workspace_invitations TO bizpilot_runtime")
    op.execute("GRANT UPDATE (status) ON workspace_invitations TO bizpilot_runtime")
    # workspace_signups: no runtime access at all.

    # Members: owners/admins change role or status; every change bumps permission_version.
    op.execute("GRANT UPDATE (role, status, permission_version, updated_at) ON memberships TO bizpilot_runtime")
    # Linking an employee record to a member's login (people.manage).
    op.execute(f"CREATE POLICY employees_runtime_update ON employees FOR UPDATE TO bizpilot_runtime "
               f"USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})")
    op.execute("GRANT UPDATE (membership_id) ON employees TO bizpilot_runtime")

    for table, clause in _OWNER_POLICIES.items():
        op.execute(f"CREATE POLICY {table}_definer_signup ON {table} {clause}")
    op.execute(_LIST_WORKSPACES)
    op.execute(_CREATE_WORKSPACE)
    op.execute(_ACCEPT_INVITATION)
    for signature in _FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator")


def downgrade() -> None:
    for signature in _FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    for table in ("audit_events", "locations"):
        op.execute(f"DROP POLICY IF EXISTS {table}_definer_signup ON {table}")
    op.execute("REVOKE UPDATE (membership_id) ON employees FROM bizpilot_runtime")
    op.execute("DROP POLICY IF EXISTS employees_runtime_update ON employees")
    op.execute("REVOKE UPDATE (role, status, permission_version, updated_at) ON memberships FROM bizpilot_runtime")
    op.drop_table("workspace_invitations")
    op.drop_table("workspace_signups")
    op.drop_column("memberships", "email")
