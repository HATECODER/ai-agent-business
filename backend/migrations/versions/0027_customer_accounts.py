"""Customer accounts: a login that buys from shops, never a member of them.

A customer signs in with the same identity provider as staff, but gets no membership, so
every staff endpoint keeps refusing them. What a customer may see in a shop is a set of
grants in ``customer_links``. Each grant names exactly one thing:

* ``quotation_id`` or ``order_id``: one document, granted by opening its secret customer
  link while signed in. A forwarded link exposes that one document, never the history.
* ``customer_id`` or ``lead_id``: the whole history of that customer or lead, granted only
  by the shop's own invitation (``customer_invitations``) or, later, by the customer's
  own signed-in chat.

All customer reads and links go through SECURITY DEFINER functions callable only by the
authenticator role. They derive the shop and the grants from the caller's issuer and
subject, never from the request. Members can read grants and revoke them, create and
revoke invitations, and nothing else; only the functions create grants.
"""

import sqlalchemy as sa
from alembic import op

revision = "0027_customer_accounts"
down_revision = "0026_follow_ups"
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

# Both functions find the caller's active identity the same way, honouring a forced
# sign-out (tokens_valid_after).
_SHOPS = """
CREATE FUNCTION bizpilot_customer_shops(
    auth_issuer text, auth_subject text, token_issued_at timestamptz
) RETURNS TABLE (shop_id uuid, shop_name text, linked_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT tenant.id, COALESCE(profile.shop_name, tenant.display_name)::text, min(link.created_at)
      FROM public.customer_links AS link
      JOIN public.tenants AS tenant ON tenant.id = link.tenant_id AND tenant.status = 'active'
      LEFT JOIN public.business_profiles AS profile ON profile.tenant_id = tenant.id
     WHERE link.identity_id = (SELECT i.id FROM public.identities AS i
                          WHERE i.issuer = auth_issuer AND i.subject = auth_subject AND i.status = 'active'
                            AND (i.tokens_valid_after IS NULL OR token_issued_at >= i.tokens_valid_after)) AND link.revoked_at IS NULL
     GROUP BY tenant.id, profile.shop_name, tenant.display_name
     ORDER BY 2, 1
     LIMIT 50
$$
"""

# NULL when the caller has no live grant in that shop. Only the columns the public quotation
# and pay pages already show; never another customer's name, phone or anything internal.
_VIEW = """
CREATE FUNCTION bizpilot_customer_view(
    auth_issuer text, auth_subject text, token_issued_at timestamptz, shop uuid
) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    WITH grants AS (
        SELECT link.customer_id, link.lead_id, link.quotation_id, link.order_id
          FROM public.customer_links AS link
          JOIN public.tenants AS tenant ON tenant.id = link.tenant_id AND tenant.status = 'active'
         WHERE link.tenant_id = shop AND link.revoked_at IS NULL AND link.identity_id = (SELECT i.id FROM public.identities AS i
                          WHERE i.issuer = auth_issuer AND i.subject = auth_subject AND i.status = 'active'
                            AND (i.tokens_valid_after IS NULL OR token_issued_at >= i.tokens_valid_after))
    ), quotes AS (
        SELECT q.id, q.quote_key, q.status, q.valid_until, q.total_minor, q.order_id, q.created_at
          FROM public.quotations AS q
         WHERE q.tenant_id = shop AND q.status <> 'cancelled'
           AND EXISTS (SELECT 1 FROM grants AS g
                        WHERE g.quotation_id = q.id OR g.customer_id = q.customer_id OR g.lead_id = q.lead_id)
         ORDER BY q.created_at DESC
         LIMIT 50
    ), sales AS (
        SELECT o.order_key, o.order_date, o.status, o.total_amount_minor, o.amount_received_minor
          FROM public.orders AS o
         WHERE o.tenant_id = shop
           AND (EXISTS (SELECT 1 FROM grants AS g WHERE g.order_id = o.id OR g.customer_id = o.customer_id)
                OR EXISTS (SELECT 1 FROM quotes WHERE quotes.order_id = o.id))
         ORDER BY o.order_date DESC, o.order_key
         LIMIT 50
    )
    SELECT CASE WHEN NOT EXISTS (SELECT 1 FROM grants) THEN NULL ELSE jsonb_build_object(
        'shop_name', (SELECT COALESCE(profile.shop_name, tenant.display_name)
                        FROM public.tenants AS tenant
                        LEFT JOIN public.business_profiles AS profile ON profile.tenant_id = tenant.id
                       WHERE tenant.id = shop),
        'contact_info', COALESCE((SELECT profile.contact_info FROM public.business_profiles AS profile
                                   WHERE profile.tenant_id = shop), ''),
        'full_history', EXISTS (SELECT 1 FROM grants WHERE customer_id IS NOT NULL OR lead_id IS NOT NULL),
        'quotations', COALESCE((SELECT jsonb_agg(jsonb_build_object(
                'quote_key', quote_key, 'status', status, 'valid_until', valid_until,
                'total_minor', total_minor, 'created_at', created_at) ORDER BY created_at DESC)
            FROM quotes), '[]'::jsonb),
        'orders', COALESCE((SELECT jsonb_agg(jsonb_build_object(
                'order_key', order_key, 'order_date', order_date, 'status', status,
                'total_minor', total_amount_minor, 'received_minor', amount_received_minor,
                'outstanding_minor', total_amount_minor - amount_received_minor)
                ORDER BY order_date DESC, order_key)
            FROM sales), '[]'::jsonb)
    ) END
$$
"""

# Outcomes: linked, already, not_found, used, expired, wrong_email, invalid or denied.
_LINK = r"""
CREATE FUNCTION bizpilot_customer_link(
    auth_issuer text, auth_subject text, token_issued_at timestamptz, verified_email text,
    link_kind text, link_hash text
) RETURNS TABLE (outcome text, shop_id uuid, shop_name text)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    clean_email text := lower(btrim(COALESCE(verified_email, '')));
    target record;
    invite record;
    ident uuid;
    grant_id uuid;
    shop_label text;
BEGIN
    IF link_kind NOT IN ('quote', 'pay', 'invite') OR COALESCE(link_hash, '') !~ '^[0-9a-f]{64}$' THEN
        RETURN QUERY SELECT 'not_found'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;
    IF char_length(clean_email) NOT BETWEEN 3 AND 254 OR clean_email !~ '^[^@[:space:]]+@[^@[:space:]]+$' THEN
        RETURN QUERY SELECT 'invalid'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;

    IF link_kind = 'quote' THEN
        SELECT l.tenant_id AS tenant_id, NULL::uuid AS customer_id, NULL::uuid AS lead_id,
               q.id AS quotation_id, NULL::uuid AS order_id, 'quote_link'::text AS via
          INTO target
          FROM public.quotation_links AS l
          JOIN public.quotations AS q ON q.tenant_id = l.tenant_id AND q.id = l.quotation_id
          JOIN public.tenants AS t ON t.id = l.tenant_id AND t.status = 'active'
         WHERE l.token_hash = link_hash AND l.revoked_at IS NULL AND l.expires_at > CURRENT_TIMESTAMP
           AND q.status <> 'cancelled';
        IF NOT FOUND THEN
            RETURN QUERY SELECT 'not_found'::text, NULL::uuid, NULL::text;
            RETURN;
        END IF;
    ELSIF link_kind = 'pay' THEN
        SELECT l.tenant_id AS tenant_id, NULL::uuid AS customer_id, NULL::uuid AS lead_id,
               NULL::uuid AS quotation_id, l.order_id AS order_id, 'pay_link'::text AS via
          INTO target
          FROM public.invoice_links AS l
          JOIN public.tenants AS t ON t.id = l.tenant_id AND t.status = 'active'
         WHERE l.token_hash = link_hash AND l.revoked_at IS NULL AND l.expires_at > CURRENT_TIMESTAMP;
        IF NOT FOUND THEN
            RETURN QUERY SELECT 'not_found'::text, NULL::uuid, NULL::text;
            RETURN;
        END IF;
    ELSE
        SELECT i.id, i.tenant_id, i.customer_id, i.lead_id, i.email, i.status, i.expires_at
          INTO invite
          FROM public.customer_invitations AS i
          JOIN public.tenants AS t ON t.id = i.tenant_id AND t.status = 'active'
         WHERE i.token_hash = link_hash
           FOR UPDATE OF i;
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
        IF invite.email IS NOT NULL AND invite.email <> clean_email THEN
            RETURN QUERY SELECT 'wrong_email'::text, NULL::uuid, NULL::text;
            RETURN;
        END IF;
        SELECT invite.tenant_id AS tenant_id, invite.customer_id AS customer_id, invite.lead_id AS lead_id,
               NULL::uuid AS quotation_id, NULL::uuid AS order_id, 'invite'::text AS via
          INTO target;
    END IF;

    INSERT INTO public.identities (id, issuer, subject, display_name)
    VALUES (gen_random_uuid(), auth_issuer, auth_subject, left(clean_email, 160))
    ON CONFLICT (issuer, subject) DO NOTHING;
    -- Locking the identity serialises two links by the same login.
    SELECT i.id INTO ident FROM public.identities AS i
     WHERE i.issuer = auth_issuer AND i.subject = auth_subject AND i.status = 'active'
       AND (i.tokens_valid_after IS NULL OR token_issued_at >= i.tokens_valid_after)
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'denied'::text, NULL::uuid, NULL::text;
        RETURN;
    END IF;

    SELECT COALESCE(p.shop_name, t.display_name)::text INTO shop_label
      FROM public.tenants AS t LEFT JOIN public.business_profiles AS p ON p.tenant_id = t.id
     WHERE t.id = target.tenant_id;
    SELECT l.id INTO grant_id FROM public.customer_links AS l
     WHERE l.tenant_id = target.tenant_id AND l.identity_id = ident AND l.revoked_at IS NULL
       AND l.customer_id IS NOT DISTINCT FROM target.customer_id
       AND l.lead_id IS NOT DISTINCT FROM target.lead_id
       AND l.quotation_id IS NOT DISTINCT FROM target.quotation_id
       AND l.order_id IS NOT DISTINCT FROM target.order_id;
    IF FOUND THEN
        RETURN QUERY SELECT 'already'::text, target.tenant_id, shop_label;
        RETURN;
    END IF;

    grant_id := gen_random_uuid();
    INSERT INTO public.customer_links (id, tenant_id, identity_id, customer_id, lead_id,
        quotation_id, order_id, linked_via)
    VALUES (grant_id, target.tenant_id, ident, target.customer_id, target.lead_id,
        target.quotation_id, target.order_id, target.via);
    IF link_kind = 'invite' THEN
        UPDATE public.customer_invitations
           SET status = 'accepted', accepted_at = CURRENT_TIMESTAMP, accepted_identity_id = ident
         WHERE id = invite.id;
    END IF;
    INSERT INTO public.audit_events (id, tenant_id, membership_id, identity_id, event_type,
        target_type, target_id, outcome, correlation_id)
    VALUES (gen_random_uuid(), target.tenant_id, NULL, ident, 'customer.linked', 'customer_link',
        grant_id::text, 'succeeded', 'customer-' || target.via);
    RETURN QUERY SELECT 'linked'::text, target.tenant_id, shop_label;
END;
$$
"""

FUNCTIONS = (
    ("bizpilot_customer_shops(text, text, timestamptz)", _SHOPS),
    ("bizpilot_customer_view(text, text, timestamptz, uuid)", _VIEW),
    ("bizpilot_customer_link(text, text, timestamptz, text, text, text)", _LINK),
)
_TABLES = ("customer_links", "customer_invitations")


def _policy(table: str, command: str) -> None:
    clause = {"select": f"USING ({_TENANT_CONTEXT})",
              "insert": f"WITH CHECK ({_TENANT_CONTEXT})",
              "update": f"USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"}[command]
    op.execute(f"CREATE POLICY {table}_runtime_{command} ON {table} "
               f"FOR {command.upper()} TO bizpilot_runtime {clause}")


def upgrade() -> None:
    now = sa.text("CURRENT_TIMESTAMP")
    op.create_table(
        "customer_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("identity_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid()),
        sa.Column("lead_id", sa.Uuid()),
        sa.Column("quotation_id", sa.Uuid()),
        sa.Column("order_id", sa.Uuid()),
        sa.Column("linked_via", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_by_membership_id", sa.Uuid()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["identity_id"], ["identities.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "customer_id"], ["customers.tenant_id", "customers.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "lead_id"], ["leads.tenant_id", "leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "quotation_id"], ["quotations.tenant_id", "quotations.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "order_id"], ["orders.tenant_id", "orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "revoked_by_membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("num_nonnulls(customer_id, lead_id, quotation_id, order_id) = 1",
                           name="ck_customer_links_one_target"),
        sa.CheckConstraint("linked_via IN ('quote_link', 'pay_link', 'invite', 'chat')",
                           name="ck_customer_links_via"),
        sa.CheckConstraint("(quotation_id IS NULL OR linked_via = 'quote_link') "
                           "AND (order_id IS NULL OR linked_via = 'pay_link') "
                           "AND (customer_id IS NULL AND lead_id IS NULL OR linked_via IN ('invite', 'chat'))",
                           name="ck_customer_links_scope"),
        sa.CheckConstraint("(revoked_at IS NULL) = (revoked_by_membership_id IS NULL)",
                           name="ck_customer_links_revoked"),
    )
    # One live grant per login and target; the targets are random UUIDs, so they never clash.
    op.create_index("uq_customer_links_live", "customer_links",
                    ["tenant_id", "identity_id", sa.text("COALESCE(customer_id, lead_id, quotation_id, order_id)")],
                    unique=True, postgresql_where=sa.text("revoked_at IS NULL"))
    op.create_index("ix_customer_links_identity", "customer_links", ["identity_id"],
                    postgresql_where=sa.text("revoked_at IS NULL"))
    op.create_table(
        "customer_invitations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid()),
        sa.Column("lead_id", sa.Uuid()),
        # Optional: when set, only a login with this verified email can accept.
        sa.Column("email", sa.String(254)),
        # SHA-256 of the 128-bit token; the token itself is never stored.
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("invited_by_membership_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("accepted_identity_id", sa.Uuid()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["accepted_identity_id"], ["identities.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["tenant_id", "customer_id"], ["customers.tenant_id", "customers.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "lead_id"], ["leads.tenant_id", "leads.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "invited_by_membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("token_hash", name="uq_customer_invitations_token_hash"),
        sa.CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="ck_customer_invitations_hash"),
        sa.CheckConstraint("num_nonnulls(customer_id, lead_id) = 1", name="ck_customer_invitations_target"),
        sa.CheckConstraint("status IN ('pending', 'accepted', 'revoked')", name="ck_customer_invitations_status"),
        sa.CheckConstraint("email IS NULL OR (email = lower(email) AND email LIKE '%_@_%')",
                           name="ck_customer_invitations_email"),
        sa.CheckConstraint("expires_at > created_at", name="ck_customer_invitations_expiry"),
    )
    op.create_index("ix_customer_invitations_tenant_status", "customer_invitations",
                    ["tenant_id", "status", "created_at"])
    # Set when a signed-in customer chats (used from C3 on).
    op.add_column("widget_sessions", sa.Column("identity_id", sa.Uuid()))
    op.create_foreign_key("fk_widget_sessions_identity", "widget_sessions", "identities",
                          ["identity_id"], ["id"], ondelete="SET NULL")

    for table in _TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        # The functions run as their owner, which forced RLS binds too. Runtime gains nothing.
        op.execute(f"CREATE POLICY {table}_definer_all ON {table} TO CURRENT_USER USING (true) WITH CHECK (true)")
    # Members see a shop's grants and may revoke one; only the functions create grants.
    _policy("customer_links", "select")
    _policy("customer_links", "update")
    op.execute("GRANT SELECT ON customer_links TO bizpilot_runtime")
    op.execute("GRANT UPDATE (revoked_at, revoked_by_membership_id) ON customer_links TO bizpilot_runtime")
    for command in ("select", "insert", "update"):
        _policy("customer_invitations", command)
    op.execute("GRANT SELECT, INSERT ON customer_invitations TO bizpilot_runtime")
    op.execute("GRANT UPDATE (status) ON customer_invitations TO bizpilot_runtime")

    for signature, body in FUNCTIONS:
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator")


def downgrade() -> None:
    for signature, _ in FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    op.drop_constraint("fk_widget_sessions_identity", "widget_sessions", type_="foreignkey")
    op.drop_column("widget_sessions", "identity_id")
    for table in reversed(_TABLES):
        op.drop_table(table)
