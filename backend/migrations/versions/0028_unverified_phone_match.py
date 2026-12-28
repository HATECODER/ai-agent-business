"""Website chat: a typed phone that matches an existing lead is marked "not verified".

A guest who types a phone number in the website chat is still linked to the open lead with
that phone, so the shop keeps one record per buyer. But anyone can type any number, so the
chat now records that the match came from a typed phone. The inbox shows it as
"phone not verified", and the lead's history says the same, so a member does not mistake a
stranger for their customer. The visitor is still not told whether the number was known.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0028_unverified_phone_match"
down_revision = "0027_customer_accounts"
branch_labels = None
depends_on = None

# The same as 0023, except that a match by phone sets widget_sessions.phone_matched and the
# lead's history entry says the phone was not verified.
_CAPTURE_LEAD = """
CREATE OR REPLACE FUNCTION bizpilot_widget_capture_lead(
    session_hash text, lead_name text, lead_phone text, lead_interest text) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    chat record;
    found_lead uuid;
    matched boolean := false;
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
        matched := found_lead IS NOT NULL;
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
            left(CASE WHEN matched
                      THEN 'Someone wrote in the website chat with this phone (not verified): '
                      ELSE 'Wrote in the website chat: ' END || lead_interest, 300), true);
    UPDATE public.widget_sessions SET lead_id = found_lead, phone_matched = matched WHERE id = chat.id;
    RETURN 'saved';
END;
$$
"""


def upgrade() -> None:
    op.add_column("widget_sessions", sa.Column("phone_matched", sa.Boolean(), nullable=False,
                                               server_default=sa.false()))
    op.execute("GRANT SELECT (phone_matched) ON widget_sessions TO bizpilot_runtime")
    op.execute(_CAPTURE_LEAD)


def downgrade() -> None:
    path = Path(__file__).with_name("0023_chat_widget.py")
    spec = importlib.util.spec_from_file_location("chat_widget_0023", path)
    before = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(before)
    for signature, body in before.FUNCTIONS:
        if signature.startswith("bizpilot_widget_capture_lead("):
            op.execute(body.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    op.execute("REVOKE SELECT (phone_matched) ON widget_sessions FROM bizpilot_runtime")
    op.drop_column("widget_sessions", "phone_matched")
