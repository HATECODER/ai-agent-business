import re
from pathlib import Path

from alembic import command
from alembic.config import Config

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_initial_migration_renders_required_rls_contract(monkeypatch, capsys):
    monkeypatch.setenv(
        "BIZPILOT_DATABASE_URL",
        "postgresql+psycopg://migration:unused@localhost/bizpilot_contract",
    )
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    command.upgrade(config, "head", sql=True)
    sql = capsys.readouterr().out

    for table in (
        "tenants",
        "identities",
        "memberships",
        "platform_staff",
        "locations",
        "audit_events",
        "products",
        "product_variants",
        "inventory_balances",
        "inventory_movements",
        "inventory_import_previews",
        "inventory_import_errors",
        "customers",
        "orders",
        "expenses",
        "tasks",
    ):
        assert f"CREATE TABLE {table}" in sql
    assert "CREATE ROLE" not in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "CREATE POLICY locations_runtime_policy" in sql
    assert "CREATE POLICY audit_events_runtime_insert" in sql
    assert "SECURITY DEFINER" in sql
    assert "NOBYPASSRLS" not in sql
    assert (
        "GRANT SELECT, INSERT, UPDATE, DELETE ON locations TO bizpilot_runtime" in sql
    )
    assert 'ALTER TABLE "locations" FORCE ROW LEVEL SECURITY' in sql
    assert 'ALTER TABLE "audit_events" FORCE ROW LEVEL SECURITY' in sql
    assert "ADD COLUMN status VARCHAR(20) DEFAULT 'active' NOT NULL" in sql
    assert "ADD COLUMN tokens_valid_after TIMESTAMP WITH TIME ZONE" in sql
    assert "CREATE OR REPLACE FUNCTION bizpilot_resolve_membership" in sql
    assert "TO bizpilot_authenticator" in sql
    for table in (
        "products",
        "product_variants",
        "inventory_balances",
        "inventory_movements",
    ):
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
        assert f"CREATE POLICY {table}_runtime_select" in sql
    assert (
        "GRANT SELECT ON products, product_variants, inventory_balances, "
        "inventory_movements TO bizpilot_runtime"
    ) in sql
    assert "GRANT INSERT ON inventory_balances" not in sql
    assert "REVOKE INSERT, UPDATE, DELETE ON locations FROM bizpilot_runtime" in sql
    for table in ("inventory_import_previews", "inventory_import_errors"):
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
        assert f"CREATE POLICY {table}_runtime_select" in sql
        assert f"CREATE POLICY {table}_runtime_insert" in sql
    assert (
        "GRANT SELECT, INSERT ON inventory_import_previews, "
        "inventory_import_errors TO bizpilot_runtime"
    ) in sql
    for table in ("customers", "orders", "expenses", "tasks"):
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
        assert f"CREATE POLICY {table}_runtime_select" in sql
    assert "GRANT SELECT ON customers, orders, expenses, tasks TO bizpilot_runtime" in sql
    for table in ("action_proposals", "action_executions", "drafts", "customer_interactions",
                  "conversations", "conversation_messages", "order_items"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
        assert f"CREATE POLICY {table}_runtime_select" in sql
    assert "GRANT SELECT ON customer_interactions TO bizpilot_runtime" in sql
    assert "GRANT UPDATE (status) ON drafts TO bizpilot_runtime" in sql
    assert "GRANT UPDATE (title, archived, updated_at) ON conversations TO bizpilot_runtime" in sql
    assert "GRANT SELECT ON order_items TO bizpilot_runtime" in sql
    assert "line_total_minor = quantity * unit_price_minor" in sql
    assert "CREATE TABLE business_profiles" in sql
    assert 'ALTER TABLE "business_profiles" FORCE ROW LEVEL SECURITY' in sql
    for suffix in ("select", "insert", "update"):
        assert f"CREATE POLICY business_profiles_runtime_{suffix}" in sql
    assert "GRANT SELECT, INSERT, UPDATE ON business_profiles TO bizpilot_runtime" in sql
    assert "CREATE POLICY tasks_runtime_update" in sql
    assert ("GRANT UPDATE (status, assignee, due_date, completed_at, updated_at) "
            "ON tasks TO bizpilot_runtime") in sql
    assert "'create_task', 'save_draft', 'update_task'" in sql
    assert "'create_task', 'save_draft', 'update_task', 'adjust_stock'" in sql
    assert "CREATE POLICY inventory_balances_runtime_update" in sql
    assert ("GRANT UPDATE (quantity, record_version, updated_at) ON inventory_balances "
            "TO bizpilot_runtime") in sql
    assert "CREATE POLICY inventory_movements_runtime_insert" in sql
    assert "GRANT INSERT ON inventory_movements TO bizpilot_runtime" in sql
    assert "CREATE TABLE workflow_rules" in sql
    assert 'ALTER TABLE "workflow_rules" FORCE ROW LEVEL SECURITY' in sql
    for suffix in ("select", "insert", "update"):
        assert f"CREATE POLICY workflow_rules_runtime_{suffix}" in sql
    assert "GRANT SELECT, INSERT, UPDATE ON workflow_rules TO bizpilot_runtime" in sql
    assert "'adjust_stock', 'set_workflow_rule')" in sql
    for table in ("suppliers", "supplier_products", "purchase_order_drafts",
                  "purchase_order_draft_lines"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
        assert f"CREATE POLICY {table}_runtime_select" in sql
    assert "GRANT SELECT ON suppliers, supplier_products TO bizpilot_runtime" in sql
    assert ("GRANT SELECT, INSERT ON purchase_order_drafts, purchase_order_draft_lines "
            "TO bizpilot_runtime") in sql
    assert "GRANT UPDATE (status) ON purchase_order_drafts TO bizpilot_runtime" in sql
    assert "line_total_minor = quantity * unit_cost_minor" in sql
    assert "'set_workflow_rule', 'draft_purchase_order')" in sql
    for table in ("services", "appointments"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
        assert f"CREATE POLICY {table}_runtime_select" in sql
    assert "CREATE POLICY appointments_runtime_insert" in sql
    assert "CREATE POLICY appointments_runtime_update" in sql
    assert "GRANT SELECT ON services TO bizpilot_runtime" in sql
    assert "GRANT SELECT, INSERT ON appointments TO bizpilot_runtime" in sql
    assert ("GRANT UPDATE (starts_at, ends_at, status, updated_at) ON appointments "
            "TO bizpilot_runtime") in sql
    assert "'draft_purchase_order', 'book_appointment', 'change_appointment')" in sql
    assert "CREATE TABLE payments" in sql
    assert 'ALTER TABLE "payments" FORCE ROW LEVEL SECURITY' in sql
    assert "CREATE POLICY payments_runtime_select" in sql
    assert "GRANT SELECT ON payments TO bizpilot_runtime" in sql
    assert "ALTER TABLE product_variants ADD COLUMN cost_price_minor BIGINT" in sql
    # 0016: payments are append-only; on orders only the amount received may change.
    assert "GRANT INSERT ON payments TO bizpilot_runtime" in sql
    assert "GRANT UPDATE ON payments" not in sql and "GRANT UPDATE ON orders" not in sql
    assert "GRANT UPDATE (amount_received_minor) ON orders TO bizpilot_runtime" in sql
    assert "CREATE POLICY payments_runtime_insert" in sql
    assert "CREATE POLICY orders_runtime_update" in sql
    assert "'change_appointment', 'record_payment')" in sql
    for table in ("employees", "attendance", "leave_requests", "hr_policies"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
        assert f"CREATE POLICY {table}_runtime_select" in sql
    assert "GRANT SELECT ON employees, attendance, hr_policies TO bizpilot_runtime" in sql
    assert "GRANT SELECT, INSERT ON leave_requests TO bizpilot_runtime" in sql
    assert "CREATE POLICY leave_requests_runtime_insert" in sql
    assert "'record_payment', 'request_leave')" in sql
    for table in ("job_openings", "applicants"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
        assert f"CREATE POLICY {table}_runtime_select" in sql
    assert "GRANT SELECT ON job_openings, applicants TO bizpilot_runtime" in sql
    assert "'message', 'job_post')" in sql
    hiring = (BACKEND_ROOT / "migrations" / "versions" / "0018_hiring.py").read_text(encoding="utf-8")
    for forbidden in ("age", "gender", "religion", "marital", "date_of_birth", "photo", "nid"):
        assert f'sa.Column("{forbidden}"' not in hiring
    for forbidden in ("salary", "national_id", "nid", "bank_account"):
        assert f'sa.Column("{forbidden}"' not in (
            BACKEND_ROOT / "migrations" / "versions" / "0017_people.py").read_text(encoding="utf-8")
    # CSV import apply: kept rows, one apply per preview, import-only inserts, no price grant.
    for table in ("inventory_import_rows", "inventory_import_applications"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
        assert f"CREATE POLICY {table}_runtime_insert" in sql
    assert "uq_import_applications_preview UNIQUE (tenant_id, preview_id)" in sql
    for table in ("products", "product_variants", "inventory_balances"):
        assert f"CREATE POLICY {table}_runtime_import_insert" in sql
    assert "source_kind = 'csv_snapshot' AND source_reference LIKE 'import:%'" in sql
    assert "GRANT UPDATE (low_stock_threshold) ON inventory_balances TO bizpilot_runtime" in sql
    assert "ON product_variants TO bizpilot_runtime" not in sql.replace(
        "GRANT INSERT ON products, product_variants, inventory_balances TO bizpilot_runtime", "")
    assert "'request_leave', 'apply_inventory_import')" in sql
    # Pay page: hashed link tokens, claims written only by the definer function.
    for table in ("payment_settings", "invoice_links", "payment_claims"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
    assert "CREATE POLICY payment_claims_runtime_insert" not in sql
    assert "GRANT SELECT ON payment_claims TO bizpilot_runtime" in sql
    assert "GRANT UPDATE (revoked_at) ON invoice_links TO bizpilot_runtime" in sql
    assert "token_hash ~ '^[0-9a-f]{64}$'" in sql
    # Leads: history is insert-only and only pipeline fields can change.
    for table in ("leads", "lead_events"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
    assert "CREATE POLICY lead_events_runtime_update" not in sql
    assert ("GRANT UPDATE (status, owner_membership_id, next_follow_up_on, lost_reason, record_version, "
            "updated_at) ON leads TO bizpilot_runtime") in sql
    # Quotations: lines and amounts are fixed at approval; the public side is two functions.
    for table in ("quotations", "quotation_items", "quotation_links"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
    assert ("GRANT UPDATE (status, customer_id, order_id, sent_at, record_version, updated_at) "
            "ON quotations TO bizpilot_runtime") in sql
    assert "CREATE POLICY quotation_items_runtime_update" not in sql
    assert re.findall(r"GRANT ([^;]*) ON quotation_links TO bizpilot_runtime", sql) == [
        "SELECT, INSERT", "UPDATE (revoked_at)"]
    for signature in ("bizpilot_public_quotation(text)", "bizpilot_accept_quotation(text)"):
        assert f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC" in sql
    for function in ("bizpilot_public_invoice(text)", "bizpilot_submit_payment_claim(text, text, text, text)"):
        assert f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC" in sql
        assert f"GRANT EXECUTE ON FUNCTION {function} TO bizpilot_authenticator" in sql
    pay = (BACKEND_ROOT / "migrations" / "versions" / "0020_invoice_pay_page.py").read_text(encoding="utf-8")
    public_invoice = pay.split("_PUBLIC_INVOICE = ", 1)[1].split("_SUBMIT_CLAIM = ", 1)[0]
    for private in ("customer", "phone", "display_name AS"):
        assert private not in public_invoice  # the public view never touches customer data
    # Workspaces and invites: signups and joins only through definer functions; member
    # changes limited to role/status/version columns; no runtime INSERT on memberships.
    for table in ("workspace_signups", "workspace_invitations"):
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
    assert "ON workspace_signups TO bizpilot_runtime" not in sql
    assert "GRANT UPDATE (status) ON workspace_invitations TO bizpilot_runtime" in sql
    assert "GRANT UPDATE (role, status, permission_version, updated_at) ON memberships TO bizpilot_runtime" in sql
    assert "GRANT UPDATE (membership_id) ON employees TO bizpilot_runtime" in sql
    assert not re.search(r"GRANT [A-Z, ]*INSERT[A-Z, ]* ON memberships", sql)
    for function in ("bizpilot_list_workspaces(text, text, timestamptz)",
                     "bizpilot_create_workspace(text, text, text, text)",
                     "bizpilot_accept_invitation(text, text, text, text)"):
        assert f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC" in sql
        assert f"GRANT EXECUTE ON FUNCTION {function} TO bizpilot_authenticator" in sql
    # Chat widget: the public side is definer functions only. Members never see a session's token hash
    # and can add only their own replies; a handoff ticket is opened only by the definer function.
    for table in ("widget_settings", "widget_sessions", "widget_messages", "handoff_tickets"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
    assert re.findall(r"GRANT ([^;]*) ON widget_sessions TO bizpilot_runtime", sql) == [
        "SELECT (id, tenant_id, lead_id, last_position, created_at, expires_at)", "UPDATE (last_position, expires_at)",
        "SELECT (phone_matched)", "SELECT (identity_id)"]
    assert not re.search(r"GRANT [A-Z, ]*INSERT[A-Z, ]* ON handoff_tickets", sql)
    assert "GRANT SELECT ON widget_messages TO bizpilot_runtime" in sql
    assert 'ALTER TABLE "follow_up_dismissals" FORCE ROW LEVEL SECURITY' in sql
    assert "GRANT SELECT, INSERT, UPDATE ON follow_up_dismissals TO bizpilot_runtime" in sql
    for signature in ("bizpilot_widget_config(text)", "bizpilot_widget_start(text, text, text)",
                      "bizpilot_widget_receive(text, text, integer)", "bizpilot_widget_reply(text, text)",
                      "bizpilot_widget_messages(text, integer)", "bizpilot_widget_catalog(text, text[])",
                      "bizpilot_widget_capture_lead(text, text, text, text)", "bizpilot_widget_handoff(text, text)"):
        assert f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC" in sql
        assert f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator" in sql
    # Customer accounts: grants are created only by definer functions. Members read them, revoke
    # them and manage invitations; customers never get a membership.
    for table in ("customer_links", "customer_invitations"):
        assert f"CREATE TABLE {table}" in sql
        assert f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY' in sql
    assert re.findall(r"GRANT ([^;]*) ON customer_links TO bizpilot_runtime", sql) == [
        "SELECT", "UPDATE (revoked_at, revoked_by_membership_id)"]
    assert re.findall(r"GRANT ([^;]*) ON customer_invitations TO bizpilot_runtime", sql) == [
        "SELECT, INSERT", "UPDATE (status)"]
    assert "num_nonnulls(customer_id, lead_id, quotation_id, order_id) = 1" in sql
    for signature in ("bizpilot_customer_shops(text, text, timestamptz)",
                      "bizpilot_customer_view(text, text, timestamptz, uuid)",
                      "bizpilot_customer_link(text, text, timestamptz, text, text, text)"):
        assert f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC" in sql
        assert f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator" in sql
    # A chat linked to an existing lead only by a typed phone is marked, and members can read the mark.
    assert "GRANT SELECT (phone_matched) ON widget_sessions TO bizpilot_runtime" in sql
    assert "(not verified)" in sql
    signature = "bizpilot_customer_document(text, text, timestamptz, uuid, text, text)"
    assert f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC" in sql
    assert f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator" in sql
    for signature in ("bizpilot_customer_chat_start(text, text, timestamptz, uuid, text)",
                      "bizpilot_customer_chat_owns(text, text, timestamptz, uuid, text)",
                      "bizpilot_customer_chats(text, text, timestamptz, uuid)", "bizpilot_widget_my_orders(text)"):
        assert f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC" in sql
        assert f"GRANT EXECUTE ON FUNCTION {signature} TO bizpilot_authenticator" in sql
    assert "GRANT DELETE" not in sql


def test_role_bootstrap_is_restricted_and_contains_no_credentials():
    sql = (BACKEND_ROOT / "sql" / "roles.sql").read_text(encoding="utf-8")
    assert "NOBYPASSRLS" in sql
    assert "NOSUPERUSER" in sql
    assert "NOCREATEROLE" in sql
    assert "NOLOGIN" in sql
    assert "bizpilot_authenticator" in sql
    executable_sql = re.sub(r"--.*$", "", sql, flags=re.MULTILINE)
    assert "PASSWORD" not in executable_sql.upper()
