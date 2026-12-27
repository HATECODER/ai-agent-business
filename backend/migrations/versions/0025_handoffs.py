"""Handoff tickets: a person takes over a website chat, and the AI stays silent until they finish.

The silence is decided here, not by the model: while a ticket is open,
``bizpilot_widget_receive`` stores the visitor's message and answers 'waiting', and
``bizpilot_widget_reply`` refuses a reply that a model was still writing.
"""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0025_handoffs"
down_revision = "0024_quotations"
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

# Messages to a person do not use the AI caps; a chat can still hold at most 500 rows.
_RECEIVE = """
CREATE OR REPLACE FUNCTION bizpilot_widget_receive(session_hash text, message text, session_cap integer)
RETURNS jsonb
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
    IF EXISTS (SELECT 1 FROM public.handoff_tickets AS h WHERE h.tenant_id = chat.tenant_id
                AND h.session_id = chat.id AND h.status <> 'resolved') THEN
        IF chat.last_position >= 500 THEN
            RETURN jsonb_build_object('status', 'session_limit');
        END IF;
        INSERT INTO public.widget_messages (tenant_id, session_id, position, role, body, to_person)
        VALUES (chat.tenant_id, chat.id, chat.last_position + 1, 'customer', message, true);
        UPDATE public.widget_sessions SET last_position = last_position + 1,
               expires_at = CURRENT_TIMESTAMP + INTERVAL '24 hours' WHERE id = chat.id;
        RETURN jsonb_build_object('status', 'waiting', 'position', chat.last_position + 1);
    END IF;
    IF chat.message_count >= session_cap THEN
        RETURN jsonb_build_object('status', 'session_limit');
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('bizpilot-widget:' || chat.tenant_id, 0));
    IF (SELECT COUNT(*) FROM public.widget_messages AS m
         WHERE m.tenant_id = chat.tenant_id AND m.role = 'customer' AND NOT m.to_person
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

# The session row is locked first, as bizpilot_widget_handoff and a member's reply do, so a ticket
# opened while the model was writing is always seen here.
_REPLY = """
CREATE OR REPLACE FUNCTION bizpilot_widget_reply(session_hash text, message text) RETURNS integer
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    chat record;
BEGIN
    SELECT s.id, s.tenant_id, s.last_position + 1 AS position INTO chat FROM public.widget_sessions AS s
     WHERE s.session_token_hash = session_hash AND s.expires_at > CURRENT_TIMESTAMP FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF EXISTS (SELECT 1 FROM public.handoff_tickets AS h WHERE h.tenant_id = chat.tenant_id
                AND h.session_id = chat.id AND h.status <> 'resolved') THEN
        RETURN NULL;
    END IF;
    UPDATE public.widget_sessions SET last_position = chat.position WHERE id = chat.id;
    INSERT INTO public.widget_messages (tenant_id, session_id, position, role, body)
    VALUES (chat.tenant_id, chat.id, chat.position, 'agent', message);
    RETURN chat.position;
END;
$$
"""

_MESSAGES = """
CREATE OR REPLACE FUNCTION bizpilot_widget_messages(session_hash text, after_position integer) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT jsonb_build_object(
        'waiting', EXISTS (SELECT 1 FROM public.handoff_tickets AS h WHERE h.tenant_id = s.tenant_id
                            AND h.session_id = s.id AND h.status <> 'resolved'),
        'messages', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                         'position', m.position, 'role', m.role, 'body', m.body) ORDER BY m.position), '[]'::jsonb)
                       FROM public.widget_messages AS m
                      WHERE m.tenant_id = s.tenant_id AND m.session_id = s.id AND m.position > after_position))
      FROM public.widget_sessions AS s
     WHERE s.session_token_hash = session_hash AND s.expires_at > CURRENT_TIMESTAMP
$$
"""

_HANDOFF = """
CREATE OR REPLACE FUNCTION bizpilot_widget_handoff(session_hash text, handoff_reason text) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    chat record;
    ticket uuid := gen_random_uuid();
BEGIN
    SELECT s.id, s.tenant_id INTO chat FROM public.widget_sessions AS s
     WHERE s.session_token_hash = session_hash AND s.expires_at > CURRENT_TIMESTAMP FOR UPDATE;
    IF NOT FOUND THEN
        RETURN 'expired';
    END IF;
    UPDATE public.widget_sessions SET handed_off_at = COALESCE(handed_off_at, CURRENT_TIMESTAMP)
     WHERE id = chat.id;
    INSERT INTO public.handoff_tickets (id, tenant_id, ticket_key, session_id, reason)
    VALUES (ticket, chat.tenant_id, 'HT-' || upper(left(replace(ticket::text, '-', ''), 8)), chat.id,
            handoff_reason)
    ON CONFLICT (tenant_id, session_id) WHERE status <> 'resolved' DO NOTHING;
    RETURN 'requested';
END;
$$
"""


def _policy(table: str, command: str, extra: str = "") -> None:
    rule = _TENANT_CONTEXT + extra
    clause = {"select": f"USING ({rule})", "insert": f"WITH CHECK ({rule})",
              "update": f"USING ({rule}) WITH CHECK ({rule})"}[command]
    op.execute(f"CREATE POLICY {table}_runtime_{command} ON {table} "
               f"FOR {command.upper()} TO bizpilot_runtime {clause}")


def upgrade() -> None:
    now = sa.text("CURRENT_TIMESTAMP")
    op.create_table(
        "handoff_tickets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("ticket_key", sa.String(20), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        sa.Column("assigned_membership_id", sa.Uuid()),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("first_reply_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["tenant_id", "session_id"], ["widget_sessions.tenant_id", "widget_sessions.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "assigned_membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("tenant_id", "ticket_key", name="uq_handoff_tickets_key"),
        sa.CheckConstraint("reason IN ('discount', 'complaint', 'custom_order', 'human_requested', "
                           "'policy_refusal')", name="ck_handoff_tickets_reason"),
        sa.CheckConstraint("status IN ('open', 'assigned', 'resolved')", name="ck_handoff_tickets_status"),
        sa.CheckConstraint("(status = 'resolved') = (resolved_at IS NOT NULL)", name="ck_handoff_tickets_resolved"),
    )
    # However often a visitor asks, a chat has at most one ticket waiting.
    op.create_index("uq_handoff_tickets_open", "handoff_tickets", ["tenant_id", "session_id"], unique=True,
                    postgresql_where=sa.text("status <> 'resolved'"))
    op.create_index("ix_handoff_tickets_time", "handoff_tickets", ["tenant_id", "status", "opened_at"])
    op.add_column("widget_messages", sa.Column("to_person", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("widget_messages", sa.Column("membership_id", sa.Uuid()))
    op.create_foreign_key("fk_widget_messages_member", "widget_messages", "memberships",
                          ["tenant_id", "membership_id"], ["tenant_id", "id"], ondelete="RESTRICT")

    op.execute('ALTER TABLE "handoff_tickets" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "handoff_tickets" FORCE ROW LEVEL SECURITY')
    _policy("handoff_tickets", "select")
    _policy("handoff_tickets", "update")
    # Tickets are opened only by bizpilot_widget_handoff.
    op.execute("GRANT SELECT ON handoff_tickets TO bizpilot_runtime")
    op.execute("GRANT UPDATE (status, assigned_membership_id, first_reply_at, resolved_at, record_version) "
               "ON handoff_tickets TO bizpilot_runtime")
    op.execute("CREATE POLICY handoff_tickets_definer_all ON handoff_tickets TO CURRENT_USER "
               "USING (true) WITH CHECK (true)")
    # Members see which lead a chat belongs to, never its token hash, and can add only their own replies.
    _policy("widget_sessions", "select")
    _policy("widget_sessions", "update")
    op.execute("GRANT SELECT (id, tenant_id, lead_id, last_position, created_at, expires_at) "
               "ON widget_sessions TO bizpilot_runtime")
    op.execute("GRANT UPDATE (last_position, expires_at) ON widget_sessions TO bizpilot_runtime")
    _policy("widget_messages", "insert", "AND role = 'owner' AND membership_id = "
            "NULLIF(current_setting('app.membership_id', true), '')::uuid")
    op.execute("GRANT INSERT ON widget_messages TO bizpilot_runtime")
    for body in (_RECEIVE, _REPLY, _MESSAGES, _HANDOFF):
        op.execute(body)


def downgrade() -> None:
    # Put back the functions exactly as 0023 made them.
    path = Path(__file__).with_name("0023_chat_widget.py")
    spec = importlib.util.spec_from_file_location("chat_widget_0023", path)
    before = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(before)
    for signature, body in before.FUNCTIONS:
        if signature.split("(")[0] in ("bizpilot_widget_receive", "bizpilot_widget_reply", "bizpilot_widget_messages",
                                       "bizpilot_widget_handoff"):
            op.execute(body.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    op.execute("REVOKE INSERT ON widget_messages FROM bizpilot_runtime")
    op.execute("DROP POLICY widget_messages_runtime_insert ON widget_messages")
    op.execute("REVOKE SELECT (id, tenant_id, lead_id, last_position, created_at, expires_at), "
               "UPDATE (last_position, expires_at) ON widget_sessions FROM bizpilot_runtime")
    for command in ("select", "update"):
        op.execute(f"DROP POLICY widget_sessions_runtime_{command} ON widget_sessions")
    op.drop_constraint("fk_widget_messages_member", "widget_messages", type_="foreignkey")
    op.drop_column("widget_messages", "membership_id")
    op.drop_column("widget_messages", "to_person")
    op.drop_table("handoff_tickets")
