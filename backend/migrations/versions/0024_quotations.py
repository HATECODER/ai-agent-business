"""Quotations: prices fixed on approval, a secret customer link, and conversion to an order.

A draft is a pending ``draft_quotation`` proposal, so a stored quotation is always approved.
"Expired" is worked out from ``valid_until`` when read. A customer's Accept goes through a
SECURITY DEFINER function keyed by the link's token hash.
"""

import sqlalchemy as sa
from alembic import op

revision = "0024_quotations"
down_revision = "0023_chat_widget"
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
_ACTIONS = ("create_task", "save_draft", "update_task", "adjust_stock", "set_workflow_rule",
            "draft_purchase_order", "book_appointment", "change_appointment", "record_payment",
            "request_leave", "apply_inventory_import", "update_lead")
_NEW_ACTIONS = ("draft_quotation", "convert_quotation")

_PUBLIC_QUOTATION = """
CREATE FUNCTION bizpilot_public_quotation(link_hash text) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
    SELECT jsonb_build_object(
        'shop_name', COALESCE(profile.shop_name, tenant.display_name),
        'contact_info', COALESCE(profile.contact_info, ''),
        'delivery_info', COALESCE(profile.delivery_info, ''),
        'quote_key', quote.quote_key, 'status', quote.status, 'valid_until', quote.valid_until,
        'note', quote.note, 'subtotal_minor', quote.subtotal_minor,
        'discount_minor', quote.discount_minor, 'total_minor', quote.total_minor,
        'lines', (SELECT jsonb_agg(jsonb_build_object(
                      'product', item.product_name || ' ' || item.variant_name, 'quantity', item.quantity,
                      'unit_price_minor', item.unit_price_minor, 'line_total_minor', item.line_total_minor)
                      ORDER BY item.line_no)
                    FROM public.quotation_items AS item
                   WHERE item.tenant_id = quote.tenant_id AND item.quotation_id = quote.id))
    FROM public.quotation_links AS link
    JOIN public.quotations AS quote ON quote.tenant_id = link.tenant_id AND quote.id = link.quotation_id
    JOIN public.tenants AS tenant ON tenant.id = link.tenant_id AND tenant.status = 'active'
    LEFT JOIN public.business_profiles AS profile ON profile.tenant_id = link.tenant_id
    WHERE link.token_hash = link_hash AND link.revoked_at IS NULL AND link.expires_at > CURRENT_TIMESTAMP
      AND quote.status <> 'cancelled'
$$
"""

_ACCEPT = """
CREATE FUNCTION bizpilot_accept_quotation(link_hash text) RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    quote record;
BEGIN
    SELECT q.id, q.tenant_id, q.lead_id, q.quote_key, q.status, q.valid_until INTO quote
      FROM public.quotation_links AS l
      JOIN public.quotations AS q ON q.tenant_id = l.tenant_id AND q.id = l.quotation_id
      JOIN public.tenants AS t ON t.id = l.tenant_id AND t.status = 'active'
     WHERE l.token_hash = link_hash AND l.revoked_at IS NULL AND l.expires_at > CURRENT_TIMESTAMP
       FOR UPDATE OF q;
    IF NOT FOUND OR quote.status = 'cancelled' THEN
        RETURN 'not_found';
    END IF;
    IF quote.status IN ('accepted', 'converted') THEN
        RETURN 'accepted';
    END IF;
    IF quote.valid_until < (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Dhaka')::date THEN
        RETURN 'expired';
    END IF;
    UPDATE public.quotations SET status = 'accepted', accepted_at = CURRENT_TIMESTAMP,
           record_version = record_version + 1, updated_at = CURRENT_TIMESTAMP
     WHERE tenant_id = quote.tenant_id AND id = quote.id;
    IF quote.lead_id IS NOT NULL THEN
        INSERT INTO public.lead_events (id, tenant_id, lead_id, kind, detail, is_contact)
        VALUES (gen_random_uuid(), quote.tenant_id, quote.lead_id, 'message',
                'Accepted quotation ' || quote.quote_key || ' on its page', true);
    END IF;
    RETURN 'accepted';
END;
$$
"""
FUNCTIONS = (("bizpilot_public_quotation(text)", _PUBLIC_QUOTATION),
             ("bizpilot_accept_quotation(text)", _ACCEPT))
_TABLES = ("quotations", "quotation_items", "quotation_links")


def _allow_actions(actions: tuple[str, ...]) -> None:
    names = ", ".join(f"'{name}'" for name in actions)
    op.drop_constraint("ck_proposals_action_type", "action_proposals", type_="check")
    op.create_check_constraint("ck_proposals_action_type", "action_proposals", f"action_type IN ({names})")


def _policy(table: str, command: str) -> None:
    clause = {"select": f"USING ({_TENANT_CONTEXT})",
              "insert": f"WITH CHECK ({_TENANT_CONTEXT})",
              "update": f"USING ({_TENANT_CONTEXT}) WITH CHECK ({_TENANT_CONTEXT})"}[command]
    op.execute(f"CREATE POLICY {table}_runtime_{command} ON {table} "
               f"FOR {command.upper()} TO bizpilot_runtime {clause}")


def upgrade() -> None:
    now = sa.text("CURRENT_TIMESTAMP")
    op.create_table(
        "quotations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("quote_key", sa.String(20), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("lead_id", sa.Uuid()),
        sa.Column("customer_id", sa.Uuid()),
        sa.Column("customer_name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="approved"),
        sa.Column("valid_until", sa.Date(), nullable=False),
        sa.Column("subtotal_minor", sa.BigInteger(), nullable=False),
        sa.Column("discount_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="BDT"),
        sa.Column("note", sa.String(300), nullable=False, server_default=""),
        sa.Column("approved_by_membership_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid()),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("record_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "lead_id"], ["leads.tenant_id", "leads.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "customer_id"], ["customers.tenant_id", "customers.id"],
                                ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "order_id"], ["orders.tenant_id", "orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "approved_by_membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("tenant_id", "quote_key", name="uq_quotations_tenant_key"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_quotations_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "proposal_id", name="uq_quotations_proposal"),
        sa.CheckConstraint("status IN ('approved', 'sent', 'accepted', 'converted', 'cancelled')",
                           name="ck_quotations_status"),
        sa.CheckConstraint("lead_id IS NOT NULL OR customer_id IS NOT NULL", name="ck_quotations_for_someone"),
        sa.CheckConstraint("discount_minor >= 0 AND discount_minor <= subtotal_minor "
                           "AND total_minor = subtotal_minor - discount_minor", name="ck_quotations_amounts"),
        sa.CheckConstraint("(status = 'converted') = (order_id IS NOT NULL)", name="ck_quotations_order"),
    )
    op.create_index("ix_quotations_tenant_time", "quotations", ["tenant_id", "created_at"])
    op.create_index("ix_quotations_tenant_lead", "quotations", ["tenant_id", "lead_id"])
    op.create_table(
        "quotation_items",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("quotation_id", sa.Uuid(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        # Names and prices are kept as quoted, whatever happens to the catalog later.
        sa.Column("variant_id", sa.Uuid(), nullable=False),
        sa.Column("sku", sa.String(120), nullable=False),
        sa.Column("product_name", sa.String(200), nullable=False),
        sa.Column("variant_name", sa.String(200), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_minor", sa.BigInteger(), nullable=False),
        sa.Column("line_total_minor", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "quotation_id", "line_no"),
        sa.ForeignKeyConstraint(["tenant_id", "quotation_id"], ["quotations.tenant_id", "quotations.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "variant_id"], ["product_variants.tenant_id", "product_variants.id"],
                                ondelete="RESTRICT"),
        sa.CheckConstraint("quantity > 0 AND unit_price_minor >= 0 "
                           "AND line_total_minor = quantity * unit_price_minor", name="ck_quotation_items_total"),
    )
    op.create_table(
        "quotation_links",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("quotation_id", sa.Uuid(), nullable=False),
        # SHA-256 of the 128-bit token; the token itself is never stored.
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_by_membership_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["tenant_id", "quotation_id"], ["quotations.tenant_id", "quotations.id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "created_by_membership_id"],
                                ["memberships.tenant_id", "memberships.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("token_hash", name="uq_quotation_links_token_hash"),
        sa.CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="ck_quotation_links_hash"),
    )
    # Sharing again revokes the earlier link, so one quotation has at most one that works.
    op.create_index("uq_quotation_links_live", "quotation_links", ["tenant_id", "quotation_id"], unique=True,
                    postgresql_where=sa.text("revoked_at IS NULL"))
    for table in _TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        for command in ("select", "insert"):
            _policy(table, command)
        op.execute(f"GRANT SELECT, INSERT ON {table} TO bizpilot_runtime")
        # The functions run as their owner, which forced RLS binds too.
        op.execute(f"CREATE POLICY {table}_definer_all ON {table} TO CURRENT_USER USING (true) WITH CHECK (true)")
    # Lines and amounts never change after approval.
    _policy("quotations", "update")
    op.execute("GRANT UPDATE (status, customer_id, order_id, sent_at, record_version, updated_at) "
               "ON quotations TO bizpilot_runtime")
    _policy("quotation_links", "update")
    op.execute("GRANT UPDATE (revoked_at) ON quotation_links TO bizpilot_runtime")
    # An approved conversion adds an order, its lines and, for a new buyer, a customer.
    for table in ("customers", "orders", "order_items"):
        _policy(table, "insert")
        op.execute(f"GRANT INSERT ON {table} TO bizpilot_runtime")
    op.execute("GRANT UPDATE (customer_id) ON leads TO bizpilot_runtime")
    for signature, body in FUNCTIONS:
        op.execute(body)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator")
    _allow_actions((*_ACTIONS, *_NEW_ACTIONS))


def downgrade() -> None:
    for signature, _ in FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    op.execute("DELETE FROM action_executions WHERE (tenant_id, proposal_id) IN (SELECT tenant_id, id "
               "FROM action_proposals WHERE action_type IN ('draft_quotation', 'convert_quotation'))")
    op.execute("DELETE FROM action_proposals WHERE action_type IN ('draft_quotation', 'convert_quotation')")
    _allow_actions(_ACTIONS)
    op.execute("REVOKE UPDATE (customer_id) ON leads FROM bizpilot_runtime")
    for table in ("customers", "orders", "order_items"):
        op.execute(f"REVOKE INSERT ON {table} FROM bizpilot_runtime")
        op.execute(f"DROP POLICY IF EXISTS {table}_runtime_insert ON {table}")
    for table in reversed(_TABLES):
        op.drop_table(table)
