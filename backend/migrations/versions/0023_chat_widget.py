"""Public chat widget: settings, visitor sessions and messages.

A visitor on the shop's own website chats without signing in. Everything the public side
can do is one of the SECURITY DEFINER functions below, callable only by the authenticator
role and keyed by the session's token hash (or the widget's public key). They return
catalog and shop facts, never stock counts, costs or customer data.
"""

import sqlalchemy as sa
from alembic import op

revision = "0023_chat_widget"
down_revision = "0022_leads"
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

_CONFIG = """
CREATE FUNCTION bizpilot_widget_config(widget_key text) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT jsonb_build_object(
        'shop_name', COALESCE(profile.shop_name, tenant.display_name),
        'contact_info', COALESCE(profile.contact_info, ''),
        'greeting_en', settings.greeting_en,
        'greeting_bn', settings.greeting_bn,
        'allowed_origins', to_jsonb(settings.allowed_origins))
    FROM public.widget_settings AS settings
    JOIN public.tenants AS tenant ON tenant.id = settings.tenant_id AND tenant.status = 'active'
    LEFT JOIN public.business_profiles AS profile ON profile.tenant_id = settings.tenant_id
    WHERE settings.public_key = widget_key AND settings.enabled
$$
"""

_START = """
CREATE FUNCTION bizpilot_widget_start(widget_key text, visitor_origin text, session_hash text) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    settings record;
BEGIN
    SELECT w.tenant_id, w.allowed_origins INTO settings
      FROM public.widget_settings AS w
      JOIN public.tenants AS t ON t.id = w.tenant_id AND t.status = 'active'
     WHERE w.public_key = widget_key AND w.enabled;
    IF NOT FOUND THEN
        RETURN 'not_found';
    END IF;
    IF NOT visitor_origin = ANY (settings.allowed_origins) THEN
        RETURN 'origin';
    END IF;
    INSERT INTO public.widget_sessions (id, tenant_id, session_token_hash, origin, expires_at)
    VALUES (gen_random_uuid(), settings.tenant_id, session_hash, visitor_origin,
            CURRENT_TIMESTAMP + INTERVAL '24 hours');
    RETURN 'started';
END;
$$
"""

# Stores the visitor's message, or says why not. The tenant lock makes the daily cap exact
# even when many visitors write at once.
_RECEIVE = """
CREATE FUNCTION bizpilot_widget_receive(session_hash text, message text, session_cap integer) RETURNS jsonb
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    chat record;
    history jsonb;
    shop jsonb;
BEGIN
    SELECT s.id, s.tenant_id, s.message_count, s.last_position, w.daily_message_cap INTO chat
      FROM public.widget_sessions AS s
      JOIN public.widget_settings AS w ON w.tenant_id = s.tenant_id AND w.enabled
      JOIN public.tenants AS t ON t.id = s.tenant_id AND t.status = 'active'
     WHERE s.session_token_hash = session_hash AND s.expires_at > CURRENT_TIMESTAMP
       FOR UPDATE OF s;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('status', 'expired');
    END IF;
    IF chat.message_count >= session_cap THEN
        RETURN jsonb_build_object('status', 'session_limit');
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('bizpilot-widget:' || chat.tenant_id, 0));
    IF (SELECT COUNT(*) FROM public.widget_messages AS m
         WHERE m.tenant_id = chat.tenant_id AND m.role = 'customer'
           AND m.created_at >= date_trunc('day', CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Dhaka')
                               AT TIME ZONE 'Asia/Dhaka') >= chat.daily_message_cap THEN
        RETURN jsonb_build_object('status', 'daily_limit');
    END IF;
    SELECT COALESCE(jsonb_agg(jsonb_build_object('role', h.role, 'body', h.body) ORDER BY h.position), '[]'::jsonb)
      INTO history
      FROM (SELECT m.role, m.body, m.position FROM public.widget_messages AS m
             WHERE m.tenant_id = chat.tenant_id AND m.session_id = chat.id
             ORDER BY m.position DESC LIMIT 12) AS h;
    INSERT INTO public.widget_messages (tenant_id, session_id, position, role, body)
    VALUES (chat.tenant_id, chat.id, chat.last_position + 1, 'customer', message);
    UPDATE public.widget_sessions
       SET message_count = message_count + 1, last_position = last_position + 1 WHERE id = chat.id;
    SELECT jsonb_build_object(
        'shop_name', COALESCE(p.shop_name, t.display_name), 'tagline', COALESCE(p.tagline, ''),
        'delivery_info', COALESCE(p.delivery_info, ''), 'payment_methods', COALESCE(p.payment_methods, ''),
        'return_policy', COALESCE(p.return_policy, ''), 'contact_info', COALESCE(p.contact_info, ''))
      INTO shop
      FROM public.tenants AS t LEFT JOIN public.business_profiles AS p ON p.tenant_id = t.id
     WHERE t.id = chat.tenant_id;
    RETURN jsonb_build_object('status', 'ok', 'history', history, 'shop', shop,
                              'position', chat.last_position + 1);
END;
$$
"""

_REPLY = """
CREATE FUNCTION bizpilot_widget_reply(session_hash text, message text) RETURNS integer
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    chat record;
BEGIN
    UPDATE public.widget_sessions SET last_position = last_position + 1
     WHERE session_token_hash = session_hash AND expires_at > CURRENT_TIMESTAMP
    RETURNING id, tenant_id, last_position INTO chat;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    INSERT INTO public.widget_messages (tenant_id, session_id, position, role, body)
    VALUES (chat.tenant_id, chat.id, chat.last_position, 'agent', message);
    RETURN chat.last_position;
END;
$$
"""

_MESSAGES = """
CREATE FUNCTION bizpilot_widget_messages(session_hash text, after_position integer) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                'position', m.position, 'role', m.role, 'body', m.body) ORDER BY m.position), '[]'::jsonb)
              FROM public.widget_messages AS m
             WHERE m.tenant_id = s.tenant_id AND m.session_id = s.id AND m.position > after_position)
      FROM public.widget_sessions AS s
     WHERE s.session_token_hash = session_hash AND s.expires_at > CURRENT_TIMESTAMP
$$
"""

# Words of three letters or more match anywhere; shorter ones ("XL", "M") only as whole words.
_CATALOG = """
CREATE FUNCTION bizpilot_widget_catalog(session_hash text, words text[]) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
               'product', f.product, 'variant', f.variant, 'price_minor', f.price, 'in_stock', f.in_stock)
               ORDER BY f.hits DESC, f.product, f.variant), '[]'::jsonb)
      FROM (
        SELECT p.name AS product, v.name AS variant, v.base_price_minor AS price,
               EXISTS (SELECT 1 FROM public.inventory_balances AS b
                        WHERE b.tenant_id = v.tenant_id AND b.variant_id = v.id AND b.quantity > 0) AS in_stock,
               (SELECT COUNT(*) FROM unnest(words) AS w
                 WHERE (char_length(w) >= 3 AND strpos(lower(p.name || ' ' || v.name || ' ' || v.sku), w) > 0)
                    OR strpos(' ' || translate(lower(p.name || ' ' || v.name || ' ' || v.sku), '-/,()', '     ') || ' ',
                              ' ' || w || ' ') > 0) AS hits
          FROM public.widget_sessions AS s
          JOIN public.product_variants AS v ON v.tenant_id = s.tenant_id AND v.active
          JOIN public.products AS p ON p.tenant_id = v.tenant_id AND p.id = v.product_id AND p.active
         WHERE s.session_token_hash = session_hash AND s.expires_at > CURRENT_TIMESTAMP
         ORDER BY hits DESC, p.name, v.name
         LIMIT 12) AS f
     WHERE f.hits > 0 OR cardinality(words) = 0
$$
"""

# One lead per session. A phone that already has an open lead is linked to it, and the
# visitor is not told, so the widget cannot be used to ask who is a customer.
_CAPTURE_LEAD = """
CREATE FUNCTION bizpilot_widget_capture_lead(
    session_hash text, lead_name text, lead_phone text, lead_interest text) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    chat record;
    found_lead uuid;
BEGIN
    SELECT s.id, s.tenant_id, s.lead_id INTO chat FROM public.widget_sessions AS s
     WHERE s.session_token_hash = session_hash AND s.expires_at > CURRENT_TIMESTAMP FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'expired';
    END IF;
    IF chat.lead_id IS NOT NULL THEN
        UPDATE public.leads SET phone = lead_phone, phone_last4 = right(lead_phone, 4),
               record_version = record_version + 1, updated_at = CURRENT_TIMESTAMP
         WHERE tenant_id = chat.tenant_id AND id = chat.lead_id AND phone IS NULL AND lead_phone IS NOT NULL;
        RETURN 'saved';
    END IF;
    IF lead_phone IS NOT NULL THEN
        PERFORM pg_advisory_xact_lock(hashtextextended('bizpilot-lead:' || chat.tenant_id || ':' || lead_phone, 0));
        SELECT l.id INTO found_lead FROM public.leads AS l
         WHERE l.tenant_id = chat.tenant_id AND l.phone = lead_phone AND l.status NOT IN ('won', 'lost') LIMIT 1;
    END IF;
    IF found_lead IS NULL THEN
        found_lead := gen_random_uuid();
        INSERT INTO public.leads (id, tenant_id, lead_key, display_name, phone, phone_last4, source, interest)
        VALUES (found_lead, chat.tenant_id, 'LD-' || upper(left(replace(found_lead::text, '-', ''), 8)),
                lead_name, lead_phone, right(lead_phone, 4), 'widget', lead_interest);
        INSERT INTO public.lead_events (id, tenant_id, lead_id, kind, detail)
        VALUES (gen_random_uuid(), chat.tenant_id, found_lead, 'created', 'Added from the website chat');
    END IF;
    INSERT INTO public.lead_events (id, tenant_id, lead_id, kind, detail, is_contact)
    VALUES (gen_random_uuid(), chat.tenant_id, found_lead, 'message',
            left('Wrote in the website chat: ' || lead_interest, 300), true);
    UPDATE public.widget_sessions SET lead_id = found_lead WHERE id = chat.id;
    RETURN 'saved';
END;
$$
"""

_HANDOFF = """
CREATE FUNCTION bizpilot_widget_handoff(session_hash text, handoff_reason text) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    chat record;
BEGIN
    SELECT s.id, s.tenant_id, s.lead_id, s.handed_off_at INTO chat FROM public.widget_sessions AS s
     WHERE s.session_token_hash = session_hash AND s.expires_at > CURRENT_TIMESTAMP FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'expired';
    END IF;
    IF chat.handed_off_at IS NULL THEN
        UPDATE public.widget_sessions SET handed_off_at = CURRENT_TIMESTAMP WHERE id = chat.id;
        IF chat.lead_id IS NOT NULL THEN
            INSERT INTO public.lead_events (id, tenant_id, lead_id, kind, detail)
            VALUES (gen_random_uuid(), chat.tenant_id, chat.lead_id, 'note',
                    'Asked for a person in the website chat: ' || replace(handoff_reason, '_', ' '));
        END IF;
    END IF;
    RETURN 'requested';
END;
$$
"""

FUNCTIONS = (
    ("bizpilot_widget_config(text)", _CONFIG),
    ("bizpilot_widget_start(text, text, text)", _START),
    ("bizpilot_widget_receive(text, text, integer)", _RECEIVE),
    ("bizpilot_widget_reply(text, text)", _REPLY),
    ("bizpilot_widget_messages(text, integer)", _MESSAGES),
    ("bizpilot_widget_catalog(text, text[])", _CATALOG),
    ("bizpilot_widget_capture_lead(text, text, text, text)", _CAPTURE_LEAD),
    ("bizpilot_widget_handoff(text, text)", _HANDOFF),
)
_OWNER_READS = ("products", "product_variants", "inventory_balances")
_OWNER_WRITES = ("widget_settings", "widget_sessions", "widget_messages", "leads", "lead_events")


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
    now = sa.text("CURRENT_TIMESTAMP")
    op.create_table(
        "widget_settings",
        sa.Column("tenant_id", sa.Uuid(), primary_key=True),
        # Not a secret: it is in the shop's page source. It only names the widget.
        sa.Column("public_key", sa.String(22), nullable=False),
        sa.Column("allowed_origins", sa.ARRAY(sa.String(200)), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("greeting_en", sa.String(200), nullable=False, server_default=""),
        sa.Column("greeting_bn", sa.String(200), nullable=False, server_default=""),
        sa.Column("daily_message_cap", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_by_membership_id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "updated_by_membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("public_key", name="uq_widget_settings_public_key"),
        sa.CheckConstraint("public_key ~ '^[A-Za-z0-9_-]{22}$'", name="ck_widget_settings_key"),
        sa.CheckConstraint("cardinality(allowed_origins) <= 5", name="ck_widget_settings_origins"),
        sa.CheckConstraint("NOT enabled OR cardinality(allowed_origins) > 0", name="ck_widget_settings_enabled"),
        sa.CheckConstraint("daily_message_cap BETWEEN 1 AND 2000", name="ck_widget_settings_cap"),
    )
    op.create_table(
        "widget_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        # SHA-256 of the 128-bit token; the token itself is never stored.
        sa.Column("session_token_hash", sa.String(64), nullable=False),
        sa.Column("origin", sa.String(200), nullable=False),
        sa.Column("message_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lead_id", sa.Uuid()),
        sa.Column("handed_off_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "lead_id"], ["leads.tenant_id", "leads.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("session_token_hash", name="uq_widget_sessions_token_hash"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_widget_sessions_tenant_id"),
        sa.CheckConstraint("session_token_hash ~ '^[0-9a-f]{64}$'", name="ck_widget_sessions_hash"),
    )
    op.create_table(
        "widget_messages",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("body", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.PrimaryKeyConstraint("tenant_id", "session_id", "position"),
        sa.ForeignKeyConstraint(["tenant_id", "session_id"], ["widget_sessions.tenant_id", "widget_sessions.id"],
                                ondelete="CASCADE"),
        sa.CheckConstraint("role IN ('customer', 'agent', 'owner')", name="ck_widget_messages_role"),
    )
    op.create_index("ix_widget_messages_tenant_time", "widget_messages", ["tenant_id", "created_at"])

    _rls("widget_settings", "select", "insert", "update")
    op.execute("GRANT SELECT, INSERT, UPDATE ON widget_settings TO bizpilot_runtime")
    _rls("widget_sessions")  # no member access: only the functions below touch it
    _rls("widget_messages", "select")
    op.execute("GRANT SELECT ON widget_messages TO bizpilot_runtime")

    # The functions run as their owner (this migration's role), and forced RLS binds the
    # owner too, so it needs explicit policies. bizpilot_runtime gains nothing from them.
    for table in _OWNER_READS:
        op.execute(f"CREATE POLICY {table}_definer_read ON {table} FOR SELECT TO CURRENT_USER USING (true)")
    for table in _OWNER_WRITES:
        op.execute(f"CREATE POLICY {table}_definer_all ON {table} TO CURRENT_USER USING (true) WITH CHECK (true)")
    for signature, body in FUNCTIONS:
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator")


def downgrade() -> None:
    for signature, _ in FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    for table in _OWNER_READS:
        op.execute(f"DROP POLICY IF EXISTS {table}_definer_read ON {table}")
    for table in ("leads", "lead_events"):
        op.execute(f"DROP POLICY IF EXISTS {table}_definer_all ON {table}")
    op.drop_table("widget_messages")
    op.drop_table("widget_sessions")
    op.drop_table("widget_settings")
