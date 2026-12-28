"""Customer accounts: open a quotation or bill from the customer area, accept it, or report a payment.

The shop already shares each quotation and bill through a secret link, and the public
functions behind those links decide what is shown and what an accept or payment report does.
``bizpilot_customer_document`` lets a signed-in customer reach the same thing without
holding the link: for a document their grants cover (the same rules as
``bizpilot_customer_view``), it returns the hash of the shop's newest live link, which the
API passes straight to the public functions in the same transaction. The link itself is
never shown, and the shop still decides: no live link, nothing to open.

``bizpilot_customer_view`` now says which listed documents can be opened.
"""

import importlib.util
from pathlib import Path

from alembic import op

revision = "0029_customer_documents"
down_revision = "0028_unverified_phone_match"
branch_labels = None
depends_on = None

# NULL unless the caller's live grants cover the document and the shop has a live link for it.
_DOCUMENT = """
CREATE FUNCTION bizpilot_customer_document(
    auth_issuer text, auth_subject text, token_issued_at timestamptz, shop uuid, doc_kind text, doc_key text
) RETURNS text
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
        SELECT q.id, q.quote_key, q.order_id
          FROM public.quotations AS q
         WHERE q.tenant_id = shop AND q.status <> 'cancelled'
           AND EXISTS (SELECT 1 FROM grants AS g
                        WHERE g.quotation_id = q.id OR g.customer_id = q.customer_id OR g.lead_id = q.lead_id)
    ), sales AS (
        SELECT o.id, o.order_key
          FROM public.orders AS o
         WHERE o.tenant_id = shop
           AND (EXISTS (SELECT 1 FROM grants AS g WHERE g.order_id = o.id OR g.customer_id = o.customer_id)
                OR EXISTS (SELECT 1 FROM quotes WHERE quotes.order_id = o.id))
    )
    SELECT CASE doc_kind
        WHEN 'quote' THEN (
            SELECT l.token_hash FROM public.quotation_links AS l JOIN quotes AS q ON q.id = l.quotation_id
             WHERE l.tenant_id = shop AND q.quote_key = doc_key
               AND l.revoked_at IS NULL AND l.expires_at > CURRENT_TIMESTAMP
             ORDER BY l.expires_at DESC LIMIT 1)
        WHEN 'pay' THEN (
            SELECT l.token_hash FROM public.invoice_links AS l JOIN sales AS s ON s.id = l.order_id
             WHERE l.tenant_id = shop AND s.order_key = doc_key
               AND l.revoked_at IS NULL AND l.expires_at > CURRENT_TIMESTAMP
             ORDER BY l.expires_at DESC LIMIT 1)
    END
$$
"""

# The same as 0027, plus can_open on each quotation and order.
_VIEW = """
CREATE OR REPLACE FUNCTION bizpilot_customer_view(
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
        SELECT q.id, q.quote_key, q.status, q.valid_until, q.total_minor, q.order_id, q.created_at,
               EXISTS (SELECT 1 FROM public.quotation_links AS l
                        WHERE l.tenant_id = q.tenant_id AND l.quotation_id = q.id
                          AND l.revoked_at IS NULL AND l.expires_at > CURRENT_TIMESTAMP) AS can_open
          FROM public.quotations AS q
         WHERE q.tenant_id = shop AND q.status <> 'cancelled'
           AND EXISTS (SELECT 1 FROM grants AS g
                        WHERE g.quotation_id = q.id OR g.customer_id = q.customer_id OR g.lead_id = q.lead_id)
         ORDER BY q.created_at DESC
         LIMIT 50
    ), sales AS (
        SELECT o.order_key, o.order_date, o.status, o.total_amount_minor, o.amount_received_minor,
               o.status IN ('confirmed', 'delivered') AND EXISTS (
                   SELECT 1 FROM public.invoice_links AS l
                    WHERE l.tenant_id = o.tenant_id AND l.order_id = o.id
                      AND l.revoked_at IS NULL AND l.expires_at > CURRENT_TIMESTAMP) AS can_open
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
                'total_minor', total_minor, 'created_at', created_at, 'can_open', can_open)
                ORDER BY created_at DESC)
            FROM quotes), '[]'::jsonb),
        'orders', COALESCE((SELECT jsonb_agg(jsonb_build_object(
                'order_key', order_key, 'order_date', order_date, 'status', status,
                'total_minor', total_amount_minor, 'received_minor', amount_received_minor,
                'outstanding_minor', total_amount_minor - amount_received_minor, 'can_open', can_open)
                ORDER BY order_date DESC, order_key)
            FROM sales), '[]'::jsonb)
    ) END
$$
"""

FUNCTIONS = (("bizpilot_customer_document(text, text, timestamptz, uuid, text, text)", _DOCUMENT),)


def upgrade() -> None:
    for signature, body in FUNCTIONS:
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator")
    op.execute(_VIEW)  # keeps its owner and grants


def downgrade() -> None:
    path = Path(__file__).with_name("0027_customer_accounts.py")
    spec = importlib.util.spec_from_file_location("customer_accounts_0027", path)
    before = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(before)
    for signature, body in before.FUNCTIONS:
        if signature.startswith("bizpilot_customer_view("):
            op.execute(body.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    for signature, _body in FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
