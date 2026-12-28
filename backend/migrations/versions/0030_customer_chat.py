"""Customer accounts: a signed-in customer chats with a shop from the customer area.

The chat is the website chat (same sales agent, same caps, same human takeover), started
by a definer function instead of a visitor check. It is open only to a login with a live
grant in that shop, and only while the shop has its website chat switched on.

The chat belongs to a lead of the customer's own: the lead they were invited as, an earlier
chat's lead, or a new one made now together with a ``chat`` grant. It is never matched to
another lead by a typed phone. Members see such chats as from a verified customer.

``bizpilot_widget_my_orders`` gives the sales agent the signed-in customer's own
quotations and orders in this shop, through ``bizpilot_customer_view``; a guest chat gets
nothing.
"""

from alembic import op

revision = "0030_customer_chat"
down_revision = "0029_customer_documents"
branch_labels = None
depends_on = None

# 'started', 'off' (the shop's chat is switched off) or 'not_found' (no live grant here).
_START = """
CREATE FUNCTION bizpilot_customer_chat_start(
    auth_issuer text, auth_subject text, token_issued_at timestamptz, shop uuid, session_hash text
) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    caller record;
    chat_lead uuid;
    invited_customer uuid;
BEGIN
    IF COALESCE(session_hash, '') !~ '^[0-9a-f]{64}$' THEN
        RETURN 'not_found';
    END IF;

    SELECT i.id, i.display_name INTO caller FROM public.identities AS i
     WHERE i.issuer = auth_issuer AND i.subject = auth_subject AND i.status = 'active'
       AND (i.tokens_valid_after IS NULL OR token_issued_at >= i.tokens_valid_after);
    IF NOT FOUND THEN
        RETURN 'not_found';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.customer_links AS l
          JOIN public.tenants AS t ON t.id = l.tenant_id AND t.status = 'active'
         WHERE l.tenant_id = shop AND l.identity_id = caller.id AND l.revoked_at IS NULL) THEN
        RETURN 'not_found';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM public.widget_settings AS w WHERE w.tenant_id = shop AND w.enabled) THEN
        RETURN 'off';
    END IF;
    -- One chat lead per login and shop, even when two chats start at once.
    PERFORM pg_advisory_xact_lock(hashtextextended('bizpilot-customer-chat:' || shop || ':' || caller.id, 0));
    SELECT l.lead_id INTO chat_lead
      FROM public.customer_links AS l
     WHERE l.tenant_id = shop AND l.identity_id = caller.id AND l.revoked_at IS NULL AND l.lead_id IS NOT NULL
     ORDER BY l.linked_via = 'invite' DESC, l.created_at
     LIMIT 1;
    IF chat_lead IS NULL THEN
        SELECT l.customer_id INTO invited_customer
          FROM public.customer_links AS l
         WHERE l.tenant_id = shop AND l.identity_id = caller.id AND l.revoked_at IS NULL
           AND l.customer_id IS NOT NULL
         ORDER BY l.created_at
         LIMIT 1;
        chat_lead := gen_random_uuid();
        INSERT INTO public.leads (id, tenant_id, lead_key, customer_id, display_name, source)
        VALUES (chat_lead, shop, 'LD-' || upper(left(replace(chat_lead::text, '-', ''), 8)), invited_customer,
                CASE WHEN char_length(btrim(COALESCE(caller.display_name, ''))) >= 2
                     THEN left(btrim(caller.display_name), 120) ELSE 'Customer account' END,
                'widget');
        INSERT INTO public.lead_events (id, tenant_id, lead_id, kind, detail)
        VALUES (gen_random_uuid(), shop, chat_lead, 'created', 'Added from a signed-in customer chat');
        INSERT INTO public.customer_links (id, tenant_id, identity_id, lead_id, linked_via)
        VALUES (gen_random_uuid(), shop, caller.id, chat_lead, 'chat');
    END IF;
    INSERT INTO public.widget_sessions (id, tenant_id, session_token_hash, origin, expires_at, identity_id, lead_id)
    VALUES (gen_random_uuid(), shop, session_hash, 'bizpilot:customer-area',
            CURRENT_TIMESTAMP + INTERVAL '24 hours', caller.id, chat_lead);
    RETURN 'started';
END;
$$
"""

# True while the chat is live, started by this login in this shop, and the login still has a grant.
_OWNS = """
CREATE FUNCTION bizpilot_customer_chat_owns(
    auth_issuer text, auth_subject text, token_issued_at timestamptz, shop uuid, session_hash text
) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    caller record;
BEGIN

    SELECT i.id, i.display_name INTO caller FROM public.identities AS i
     WHERE i.issuer = auth_issuer AND i.subject = auth_subject AND i.status = 'active'
       AND (i.tokens_valid_after IS NULL OR token_issued_at >= i.tokens_valid_after);
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.customer_links AS l
          JOIN public.tenants AS t ON t.id = l.tenant_id AND t.status = 'active'
         WHERE l.tenant_id = shop AND l.identity_id = caller.id AND l.revoked_at IS NULL) THEN
        RETURN false;
    END IF;

    RETURN EXISTS (SELECT 1 FROM public.widget_sessions AS s
                    WHERE s.session_token_hash = session_hash AND s.tenant_id = shop
                      AND s.identity_id = caller.id AND s.expires_at > CURRENT_TIMESTAMP);
END;
$$
"""

# The login's past chats with this shop (newest 100 messages), and whether a new one can start.
# NULL when the login has no live grant here.
_HISTORY = """
CREATE FUNCTION bizpilot_customer_chats(
    auth_issuer text, auth_subject text, token_issued_at timestamptz, shop uuid
) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    caller record;
BEGIN

    SELECT i.id, i.display_name INTO caller FROM public.identities AS i
     WHERE i.issuer = auth_issuer AND i.subject = auth_subject AND i.status = 'active'
       AND (i.tokens_valid_after IS NULL OR token_issued_at >= i.tokens_valid_after);
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.customer_links AS l
          JOIN public.tenants AS t ON t.id = l.tenant_id AND t.status = 'active'
         WHERE l.tenant_id = shop AND l.identity_id = caller.id AND l.revoked_at IS NULL) THEN
        RETURN NULL;
    END IF;

    RETURN jsonb_build_object(
        'available', EXISTS (SELECT 1 FROM public.widget_settings AS w WHERE w.tenant_id = shop AND w.enabled),
        'messages', COALESCE((
            SELECT jsonb_agg(jsonb_build_object('role', recent.role, 'body', recent.body,
                                                'created_at', recent.created_at)
                             ORDER BY recent.created_at, recent.position)
              FROM (SELECT m.role, m.body, m.created_at, m.position
                      FROM public.widget_messages AS m
                      JOIN public.widget_sessions AS s ON s.tenant_id = m.tenant_id AND s.id = m.session_id
                     WHERE s.tenant_id = shop AND s.identity_id = caller.id
                     ORDER BY m.created_at DESC, m.position DESC
                     LIMIT 100) AS recent), '[]'::jsonb));
END;
$$
"""

# The signed-in customer's own quotations and orders in this shop, for the sales agent.
_MY_ORDERS = """
CREATE FUNCTION bizpilot_widget_my_orders(session_hash text) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT public.bizpilot_customer_view(i.issuer, i.subject, CURRENT_TIMESTAMP, s.tenant_id)
      FROM public.widget_sessions AS s
      JOIN public.identities AS i ON i.id = s.identity_id
     WHERE s.session_token_hash = session_hash AND s.expires_at > CURRENT_TIMESTAMP
$$
"""

FUNCTIONS = (
    ("bizpilot_customer_chat_start(text, text, timestamptz, uuid, text)", _START),
    ("bizpilot_customer_chat_owns(text, text, timestamptz, uuid, text)", _OWNS),
    ("bizpilot_customer_chats(text, text, timestamptz, uuid)", _HISTORY),
    ("bizpilot_widget_my_orders(text)", _MY_ORDERS),
)


def upgrade() -> None:
    for signature, body in FUNCTIONS:
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator")
    # Members see that a chat came from a signed-in customer.
    op.execute("GRANT SELECT (identity_id) ON widget_sessions TO bizpilot_runtime")


def downgrade() -> None:
    op.execute("REVOKE SELECT (identity_id) ON widget_sessions FROM bizpilot_runtime")
    for signature, _body in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION {signature}")
