"""Invoice pay page: payment settings, secret pay links and customer payment claims.

A customer opens a pay link without logging in. Two SECURITY DEFINER functions,
callable only by the authenticator role, read one invoice by the link's token hash
and file a payment claim. They return no customer data. A claim records nothing:
an owner or admin turns it into a ``record_payment`` proposal or dismisses it.
"""

import sqlalchemy as sa
from alembic import op

revision = "0020_pay_page"
down_revision = "0019_import_apply"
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
_BD_MOBILE = "'^01[3-9][0-9]{8}$'"
MAX_CLAIMS_PER_LINK = 3

_PUBLIC_INVOICE = """
CREATE OR REPLACE FUNCTION bizpilot_public_invoice(link_token_hash text)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT jsonb_build_object(
        'shop_name', COALESCE(profile.shop_name, tenant.display_name),
        'contact_info', COALESCE(profile.contact_info, ''),
        'invoice_number', 'INV-' || o.order_key,
        'order_date', o.order_date,
        'total_minor', o.total_amount_minor,
        'received_minor', o.amount_received_minor,
        'outstanding_minor', o.total_amount_minor - o.amount_received_minor,
        'expires_at', link.expires_at,
        'lines', COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                'product', item.product_name || ' ' || item.variant_name,
                'quantity', item.quantity,
                'line_total_minor', item.line_total_minor) ORDER BY item.line_no)
            FROM public.order_items AS item
            WHERE item.tenant_id = o.tenant_id AND item.order_id = o.id), '[]'::jsonb),
        'bkash_number', settings.bkash_number,
        'bkash_type', settings.bkash_type,
        'nagad_number', settings.nagad_number,
        'cod_enabled', COALESCE(settings.cod_enabled, false),
        'pay_note', COALESCE(settings.pay_note, ''),
        'pending_claim', EXISTS (
            SELECT 1 FROM public.payment_claims AS claim
            WHERE claim.link_id = link.id AND claim.status = 'pending')
    )
    FROM public.invoice_links AS link
    JOIN public.orders AS o ON o.tenant_id = link.tenant_id AND o.id = link.order_id
    JOIN public.tenants AS tenant ON tenant.id = link.tenant_id
    LEFT JOIN public.business_profiles AS profile ON profile.tenant_id = link.tenant_id
    LEFT JOIN public.payment_settings AS settings ON settings.tenant_id = link.tenant_id
    WHERE link.token_hash = link_token_hash
      AND link.revoked_at IS NULL
      AND link.expires_at > CURRENT_TIMESTAMP
      AND tenant.status = 'active'
      AND o.status IN ('confirmed', 'delivered')
$$
"""

_SUBMIT_CLAIM = f"""
CREATE OR REPLACE FUNCTION bizpilot_submit_payment_claim(
    link_token_hash text, claim_method text, claim_trx_id text, claim_sender_last3 text
) RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    link record;
    due bigint;
    trx text := NULLIF(upper(btrim(COALESCE(claim_trx_id, ''))), '');
    last3 text := NULLIF(btrim(COALESCE(claim_sender_last3, '')), '');
BEGIN
    SELECT l.id, l.tenant_id, l.order_id, o.total_amount_minor - o.amount_received_minor AS owed,
           s.bkash_number, s.nagad_number, COALESCE(s.cod_enabled, false) AS cod_enabled
      INTO link
      FROM public.invoice_links AS l
      JOIN public.orders AS o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
      JOIN public.tenants AS t ON t.id = l.tenant_id
      LEFT JOIN public.payment_settings AS s ON s.tenant_id = l.tenant_id
     WHERE l.token_hash = link_token_hash AND l.revoked_at IS NULL
       AND l.expires_at > CURRENT_TIMESTAMP AND t.status = 'active'
       AND o.status IN ('confirmed', 'delivered')
     FOR UPDATE OF l;
    IF NOT FOUND THEN
        RETURN 'not_found';
    END IF;
    due := link.owed;
    IF due <= 0 THEN
        RETURN 'paid';
    END IF;
    IF claim_method NOT IN ('bkash', 'nagad', 'cod')
       OR (claim_method = 'bkash' AND link.bkash_number IS NULL)
       OR (claim_method = 'nagad' AND link.nagad_number IS NULL)
       OR (claim_method = 'cod' AND NOT link.cod_enabled) THEN
        RETURN 'method_off';
    END IF;
    IF claim_method = 'cod' THEN
        trx := NULL;
        last3 := NULL;
    ELSIF trx IS NULL OR trx !~ '^[A-Z0-9]{{8,12}}$' OR last3 IS NULL OR last3 !~ '^[0-9]{{3}}$' THEN
        RETURN 'invalid';
    END IF;
    IF (SELECT COUNT(*) FROM public.payment_claims WHERE link_id = link.id) >= {MAX_CLAIMS_PER_LINK} THEN
        RETURN 'limit';
    END IF;
    IF trx IS NOT NULL AND EXISTS (
        SELECT 1 FROM public.payment_claims
         WHERE tenant_id = link.tenant_id AND method = claim_method AND trx_id = trx) THEN
        RETURN 'duplicate';
    END IF;
    INSERT INTO public.payment_claims
        (id, tenant_id, link_id, order_id, method, amount_minor, trx_id, sender_last3)
    VALUES (gen_random_uuid(), link.tenant_id, link.id, link.order_id, claim_method, due, trx, last3);
    RETURN 'received';
END;
$$
"""


_OWNER_READS = ("orders", "order_items", "business_profiles")
_OWNER_WRITES = ("payment_settings", "invoice_links", "payment_claims")


def _rls(table: str, *commands: str) -> None:
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
    for command in commands:
        clause = {"select": f"USING ({_TENANT_CONTEXT})",
                  "insert": f"WITH CHECK ({_TENANT_CONTEXT})",
                  "update": f"USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"}[command]
        op.execute(f"CREATE POLICY {table}_runtime_{command} ON {table} "
                   f"FOR {command.upper()} TO bizpilot_runtime {clause}")


def upgrade() -> None:
    op.create_table(
        "payment_settings",
        sa.Column("tenant_id", sa.Uuid(), primary_key=True),
        sa.Column("bkash_number", sa.String(11)),
        sa.Column("bkash_type", sa.String(12), nullable=False, server_default="payment"),
        sa.Column("nagad_number", sa.String(11)),
        sa.Column("cod_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("pay_note", sa.String(200), nullable=False, server_default=""),
        sa.Column("updated_by_membership_id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "updated_by_membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(f"bkash_number IS NULL OR bkash_number ~ {_BD_MOBILE}",
                           name="ck_payment_settings_bkash"),
        sa.CheckConstraint(f"nagad_number IS NULL OR nagad_number ~ {_BD_MOBILE}",
                           name="ck_payment_settings_nagad"),
        sa.CheckConstraint("bkash_type IN ('payment', 'send_money')", name="ck_payment_settings_bkash_type"),
    )
    op.create_table(
        "invoice_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        # SHA-256 of the 128-bit token; the token itself is never stored.
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_by_membership_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["tenant_id", "order_id"], ["orders.tenant_id", "orders.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "created_by_membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("token_hash", name="uq_invoice_links_token_hash"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_invoice_links_tenant_id"),
        sa.CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="ck_invoice_links_hash"),
        sa.CheckConstraint("expires_at > created_at", name="ck_invoice_links_expiry"),
    )
    op.create_table(
        "payment_claims",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("link_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("method", sa.String(10), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("trx_id", sa.String(12)),
        sa.Column("sender_last3", sa.String(3)),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decided_by_membership_id", sa.Uuid()),
        sa.Column("proposal_id", sa.Uuid()),
        sa.ForeignKeyConstraint(["tenant_id", "link_id"], ["invoice_links.tenant_id", "invoice_links.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "order_id"], ["orders.tenant_id", "orders.id"],
                                ondelete="CASCADE"),
        sa.UniqueConstraint("tenant_id", "method", "trx_id", name="uq_payment_claims_trx"),
        sa.CheckConstraint("method IN ('bkash', 'nagad', 'cod')", name="ck_payment_claims_method"),
        sa.CheckConstraint("status IN ('pending', 'recorded', 'dismissed')", name="ck_payment_claims_status"),
        sa.CheckConstraint("amount_minor > 0", name="ck_payment_claims_amount"),
        sa.CheckConstraint(
            "(method = 'cod' AND trx_id IS NULL AND sender_last3 IS NULL) OR "
            "(method <> 'cod' AND trx_id ~ '^[A-Z0-9]{8,12}$' AND sender_last3 ~ '^[0-9]{3}$')",
            name="ck_payment_claims_reference"),
    )
    op.create_index("ix_payment_claims_tenant_status", "payment_claims", ["tenant_id", "status", "created_at"])

    _rls("payment_settings", "select", "insert", "update")
    op.execute("GRANT SELECT, INSERT, UPDATE ON payment_settings TO bizpilot_runtime")
    _rls("invoice_links", "select", "insert", "update")
    op.execute("GRANT SELECT, INSERT ON invoice_links TO bizpilot_runtime")
    op.execute("GRANT UPDATE (revoked_at) ON invoice_links TO bizpilot_runtime")
    # Claims are created only by bizpilot_submit_payment_claim; members only decide them.
    _rls("payment_claims", "select", "update")
    op.execute("GRANT SELECT ON payment_claims TO bizpilot_runtime")
    op.execute("GRANT UPDATE (status, decided_at, decided_by_membership_id, proposal_id) "
               "ON payment_claims TO bizpilot_runtime")

    # The two functions run as their owner (this migration's role). Forced RLS also binds
    # the owner unless it bypasses RLS, so give the owner explicit policies. This grants
    # bizpilot_runtime nothing; the owner could already alter these tables.
    for table in _OWNER_READS:
        op.execute(f"CREATE POLICY {table}_definer_read ON {table} FOR SELECT TO CURRENT_USER USING (true)")
    for table in _OWNER_WRITES:
        op.execute(f"CREATE POLICY {table}_definer_all ON {table} TO CURRENT_USER USING (true) WITH CHECK (true)")
    op.execute(_PUBLIC_INVOICE)
    op.execute(_SUBMIT_CLAIM)
    for signature in ("bizpilot_public_invoice(text)", "bizpilot_submit_payment_claim(text, text, text, text)"):
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS bizpilot_submit_payment_claim(text, text, text, text)")
    op.execute("DROP FUNCTION IF EXISTS bizpilot_public_invoice(text)")
    for table in _OWNER_READS:
        op.execute(f"DROP POLICY IF EXISTS {table}_definer_read ON {table}")
    op.drop_table("payment_claims")
    op.drop_table("invoice_links")
    op.drop_table("payment_settings")
