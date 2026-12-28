from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from alembic import command
from alembic.config import Config
import psycopg
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from backend.app.authorization import AuthorizationDenied, MerchantRole, Permission, TenantAuthority
from backend.app.database import tenant_transaction
from backend.app.identity import VerifiedIdentity
from backend.app.inventory import database_inventory_reader
from backend.app.inventory_import import (
    ImportRejected,
    database_error_reporter,
    database_import_previewer,
)
from backend.app.memberships import persistent_authority_resolver


BACKEND_ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.getenv("BIZPILOT_TEST_DATABASE_URL", "").strip()
PSYCOPG_URL = DATABASE_URL.replace("postgresql+psycopg://", "postgresql://", 1)

TENANT_A = UUID("10000000-0000-0000-0000-000000000001")
TENANT_B = UUID("20000000-0000-0000-0000-000000000001")
IDENTITY_A = UUID("10000000-0000-0000-0000-000000000002")
IDENTITY_B = UUID("20000000-0000-0000-0000-000000000002")
MEMBERSHIP_A = UUID("10000000-0000-0000-0000-000000000003")
MEMBERSHIP_B = UUID("20000000-0000-0000-0000-000000000003")
LOCATION_A = UUID("10000000-0000-0000-0000-000000000004")
LOCATION_B = UUID("20000000-0000-0000-0000-000000000004")
PRODUCT_A = UUID("10000000-0000-0000-0000-000000000005")
PRODUCT_B = UUID("20000000-0000-0000-0000-000000000005")
VARIANT_A = UUID("10000000-0000-0000-0000-000000000006")
VARIANT_B = UUID("20000000-0000-0000-0000-000000000006")
BALANCE_A = UUID("10000000-0000-0000-0000-000000000007")
BALANCE_B = UUID("20000000-0000-0000-0000-000000000007")
VARIANT_A_2 = UUID("10000000-0000-0000-0000-000000000008")
BALANCE_A_2 = UUID("10000000-0000-0000-0000-000000000009")


pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="BIZPILOT_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)


def authority_a(permission_version=1):
    return TenantAuthority(
        identity_id=str(IDENTITY_A),
        membership_id=str(MEMBERSHIP_A),
        tenant_id=str(TENANT_A),
        role=MerchantRole.OWNER,
        permission_version=permission_version,
    )


def authority_b():
    return TenantAuthority(
        identity_id=str(IDENTITY_B),
        membership_id=str(MEMBERSHIP_B),
        tenant_id=str(TENANT_B),
        role=MerchantRole.OWNER,
        permission_version=1,
    )


@pytest.fixture(scope="module")
def migrated_database():
    roles_sql = (BACKEND_ROOT / "sql" / "roles.sql").read_text(encoding="utf-8")
    with psycopg.connect(PSYCOPG_URL, autocommit=True) as connection:
        connection.execute(roles_sql)

    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))
    command.upgrade(config, "head")
    engine = create_engine(DATABASE_URL)
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO tenants (id, slug, display_name)
            VALUES (:tenant_a, 'tenant-a', 'Tenant A'), (:tenant_b, 'tenant-b', 'Tenant B')
        """), {"tenant_a": TENANT_A, "tenant_b": TENANT_B})
        connection.execute(text("""
            INSERT INTO identities (id, issuer, subject, display_name)
            VALUES
                (:identity_a, 'https://identity.example', 'user-a', 'User A'),
                (:identity_b, 'https://identity.example', 'user-b', 'User B')
        """), {"identity_a": IDENTITY_A, "identity_b": IDENTITY_B})
        connection.execute(text("""
            INSERT INTO memberships (id, tenant_id, identity_id, role)
            VALUES
                (:membership_a, :tenant_a, :identity_a, 'owner'),
                (:membership_b, :tenant_b, :identity_b, 'owner')
        """), {
            "membership_a": MEMBERSHIP_A,
            "tenant_a": TENANT_A,
            "identity_a": IDENTITY_A,
            "membership_b": MEMBERSHIP_B,
            "tenant_b": TENANT_B,
            "identity_b": IDENTITY_B,
        })
        connection.execute(text("""
            INSERT INTO locations (id, tenant_id, code, name)
            VALUES
                (:location_a, :tenant_a, 'DHAKA-A', 'Tenant A Warehouse'),
                (:location_b, :tenant_b, 'DHAKA-B', 'Tenant B Warehouse')
        """), {
            "location_a": LOCATION_A,
            "tenant_a": TENANT_A,
            "location_b": LOCATION_B,
            "tenant_b": TENANT_B,
        })
        connection.execute(text("""
            INSERT INTO products
                (id, tenant_id, name, source_kind, source_reference, source_version, observed_at)
            VALUES
                (:product_a, :tenant_a, 'Tenant A Shirt', 'csv_snapshot', 'import-a', 'v1', CURRENT_TIMESTAMP),
                (:product_b, :tenant_b, 'Tenant B Shoe', 'csv_snapshot', 'import-b', 'v1', CURRENT_TIMESTAMP)
        """), {
            "product_a": PRODUCT_A,
            "tenant_a": TENANT_A,
            "product_b": PRODUCT_B,
            "tenant_b": TENANT_B,
        })
        connection.execute(text("""
            INSERT INTO product_variants
                (id, tenant_id, product_id, sku, name, base_price_minor, currency,
                 source_kind, source_reference, source_version, observed_at)
            VALUES
                (:variant_a, :tenant_a, :product_a, 'A-SHIRT-M', 'Medium', 125000, 'BDT',
                 'csv_snapshot', 'import-a', 'v1', CURRENT_TIMESTAMP),
                (:variant_a_2, :tenant_a, :product_a, 'A-SHIRT-L', 'Large', 125000, 'BDT',
                 'csv_snapshot', 'import-a', 'v1', CURRENT_TIMESTAMP),
                (:variant_b, :tenant_b, :product_b, 'B-SHOE-42', 'Size 42', 320000, 'BDT',
                 'csv_snapshot', 'import-b', 'v1', CURRENT_TIMESTAMP)
        """), {
            "variant_a": VARIANT_A,
            "variant_a_2": VARIANT_A_2,
            "tenant_a": TENANT_A,
            "product_a": PRODUCT_A,
            "variant_b": VARIANT_B,
            "tenant_b": TENANT_B,
            "product_b": PRODUCT_B,
        })
        connection.execute(text("""
            INSERT INTO inventory_balances
                (id, tenant_id, variant_id, location_id, quantity, low_stock_threshold,
                 source_kind, source_reference, source_version, observed_at)
            VALUES
                (:balance_a, :tenant_a, :variant_a, :location_a, 3, 5,
                 'csv_snapshot', 'import-a', 'v1', CURRENT_TIMESTAMP),
                (:balance_a_2, :tenant_a, :variant_a_2, :location_a, 10, 2,
                 'csv_snapshot', 'import-a', 'v1', CURRENT_TIMESTAMP),
                (:balance_b, :tenant_b, :variant_b, :location_b, 20, 4,
                 'csv_snapshot', 'import-b', 'v1', CURRENT_TIMESTAMP)
        """), {
            "balance_a": BALANCE_A,
            "balance_a_2": BALANCE_A_2,
            "tenant_a": TENANT_A,
            "variant_a": VARIANT_A,
            "variant_a_2": VARIANT_A_2,
            "location_a": LOCATION_A,
            "balance_b": BALANCE_B,
            "tenant_b": TENANT_B,
            "variant_b": VARIANT_B,
            "location_b": LOCATION_B,
        })
    try:
        yield engine
    finally:
        engine.dispose()
        command.downgrade(config, "base")


@pytest.fixture(autouse=True)
def reset_tenant_a_membership(migrated_database):
    with migrated_database.begin() as connection:
        connection.execute(text("""
            UPDATE memberships
            SET status = 'active', permission_version = 1
            WHERE id = :id
        """), {"id": MEMBERSHIP_A})
        connection.execute(text("""
            UPDATE identities
            SET status = 'active', tokens_valid_after = NULL
            WHERE id = :id
        """), {"id": IDENTITY_A})


def test_runtime_sees_only_active_tenant_rows(migrated_database):
    with tenant_transaction(migrated_database, authority_a()) as connection:
        rows = connection.execute(text("SELECT id, name FROM locations ORDER BY name")).mappings().all()
    assert [dict(row) for row in rows] == [{"id": LOCATION_A, "name": "Tenant A Warehouse"}]


def test_runtime_role_is_restricted_and_does_not_own_tables(migrated_database):
    with migrated_database.connect() as connection:
        roles = connection.execute(text("""
            SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls
            FROM pg_roles
            WHERE rolname IN ('bizpilot_runtime', 'bizpilot_authenticator')
            ORDER BY rolname
        """)).mappings().all()
        table_owner = connection.execute(text("""
            SELECT tableowner FROM pg_tables
            WHERE schemaname = 'public' AND tablename = 'locations'
        """)).scalar_one()
        forced_tables = set(connection.execute(text("""
            SELECT relname FROM pg_class
            WHERE relname IN ('locations', 'audit_events') AND relforcerowsecurity
        """)).scalars())
        auth_can_select_identity = connection.execute(text(
            "SELECT has_table_privilege('bizpilot_authenticator', 'identities', 'SELECT')"
        )).scalar_one()
        auth_can_resolve = connection.execute(text("""
            SELECT has_function_privilege(
                'bizpilot_authenticator',
                'bizpilot_resolve_membership(text,text,uuid,timestamptz)',
                'EXECUTE'
            )
        """)).scalar_one()
        runtime_can_resolve = connection.execute(text("""
            SELECT has_function_privilege(
                'bizpilot_runtime',
                'bizpilot_resolve_membership(text,text,uuid,timestamptz)',
                'EXECUTE'
            )
        """)).scalar_one()
    assert [dict(role) for role in roles] == [
        {
            "rolname": role_name,
            "rolsuper": False,
            "rolcreatedb": False,
            "rolcreaterole": False,
            "rolbypassrls": False,
        }
        for role_name in ("bizpilot_authenticator", "bizpilot_runtime")
    ]
    assert table_owner != "bizpilot_runtime"
    assert forced_tables == {"locations", "audit_events"}
    assert auth_can_select_identity is False
    assert auth_can_resolve is True
    assert runtime_can_resolve is False


def test_runtime_cannot_read_or_insert_cross_tenant_rows(migrated_database):
    with tenant_transaction(migrated_database, authority_a()) as connection:
        row = connection.execute(
            text("SELECT name FROM locations WHERE id = :id"), {"id": LOCATION_B}
        ).first()
    assert row is None

    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(text("""
                INSERT INTO locations (id, tenant_id, code, name)
                VALUES (:id, :tenant_id, 'FORGED', 'Forged location')
            """), {"id": UUID("30000000-0000-0000-0000-000000000001"), "tenant_id": TENANT_B})


def test_runtime_cannot_read_platform_staff(migrated_database):
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(text("SELECT identity_id FROM platform_staff")).all()


def test_inventory_reader_returns_only_current_tenant_with_source_evidence(
    migrated_database,
):
    page = database_inventory_reader(migrated_database)(authority_a(), 50, None, False)
    assert len(page.items) == 2
    item = page.items[0]
    assert item.inventory_id == BALANCE_A
    assert item.product_name == "Tenant A Shirt"
    assert item.sku == "A-SHIRT-M"
    assert item.quantity == 3
    assert item.low_stock_threshold == 5
    assert item.is_low_stock is True
    assert item.base_price_minor == 125000
    assert item.currency == "BDT"
    assert item.source_kind == "csv_snapshot"
    assert item.source_version == "v1"
    assert page.next_cursor is None

    first_page = database_inventory_reader(migrated_database)(authority_a(), 1, None, False)
    assert [entry.inventory_id for entry in first_page.items] == [BALANCE_A]
    assert first_page.next_cursor == BALANCE_A
    second_page = database_inventory_reader(migrated_database)(
        authority_a(), 1, first_page.next_cursor, False
    )
    assert [entry.inventory_id for entry in second_page.items] == [BALANCE_A_2]
    assert second_page.next_cursor is None

    low_stock = database_inventory_reader(migrated_database)(authority_a(), 1, None, True)
    assert [entry.inventory_id for entry in low_stock.items] == [BALANCE_A]


def test_runtime_inventory_is_read_only_and_cross_tenant_rows_are_hidden(
    migrated_database,
):
    with tenant_transaction(migrated_database, authority_a()) as connection:
        assert connection.execute(
            text("SELECT id FROM products WHERE id = :id"), {"id": PRODUCT_B}
        ).first() is None
        counts = {
            table: connection.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
            for table in (
                "products",
                "product_variants",
                "inventory_balances",
                "inventory_movements",
            )
        }
    assert counts == {
        "products": 1,
        "product_variants": 2,
        "inventory_balances": 2,
        "inventory_movements": 0,
    }

    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(text("""
                INSERT INTO products
                    (id, tenant_id, name, source_kind, observed_at)
                VALUES
                    (:id, :tenant_id, 'Unauthorized write', 'manual', CURRENT_TIMESTAMP)
            """), {
                "id": UUID("30000000-0000-0000-0000-000000000005"),
                "tenant_id": TENANT_A,
            })

    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(text("""
                INSERT INTO locations (id, tenant_id, code, name)
                VALUES (:id, :tenant_id, 'NO-WRITE', 'Unauthorized location')
            """), {
                "id": UUID("30000000-0000-0000-0000-000000000006"),
                "tenant_id": TENANT_A,
            })


def test_inventory_composite_keys_reject_cross_tenant_relationships(
    migrated_database,
):
    with pytest.raises(DBAPIError):
        with migrated_database.begin() as connection:
            connection.execute(text("""
                INSERT INTO product_variants
                    (id, tenant_id, product_id, sku, name, source_kind,
                     source_reference, observed_at)
                VALUES
                    (:id, :tenant_b, :product_a, 'FORGED-SKU', 'Forged',
                     'csv_snapshot', 'forged-import', CURRENT_TIMESTAMP)
            """), {
                "id": UUID("30000000-0000-0000-0000-000000000007"),
                "tenant_b": TENANT_B,
                "product_a": PRODUCT_A,
            })

    with pytest.raises(DBAPIError):
        with migrated_database.begin() as connection:
            connection.execute(text("""
                INSERT INTO inventory_movements
                    (id, tenant_id, balance_id, variant_id, location_id,
                     actor_type, quantity_before, quantity_delta, quantity_after,
                     reason, source_kind, idempotency_key)
                VALUES
                    (:id, :tenant_a, :balance_a, :wrong_variant, :location_a,
                     'system', 3, 1, 4, 'Forged relationship', 'manual', 'forged-movement')
            """), {
                "id": UUID("30000000-0000-0000-0000-000000000008"),
                "tenant_a": TENANT_A,
                "balance_a": BALANCE_A,
                "wrong_variant": VARIANT_A_2,
                "location_a": LOCATION_A,
            })


def test_import_preview_is_scanned_classified_and_tenant_isolated(migrated_database):
    scan_calls = []

    def scanner(content):
        scan_calls.append(content)

    content = (
        "product_name,variant_name,sku,location_code,location_name,quantity,"
        "low_stock_threshold,variant_options,base_price_bdt,expected_record_version\n"
        'Tenant A Shirt,Medium,A-SHIRT-M,DHAKA-A,Tenant A Warehouse,3,5,{},1250.00,1\n'
        "New Product,Default,NEW-SKU,DHAKA-A,Tenant A Warehouse,8,2,{},500.00,\n"
        "Bad Product,Default,BAD-SKU,DHAKA-A,Tenant A Warehouse,-1,2,{},500.00,\n"
    ).encode()
    preview = database_import_previewer(migrated_database, scanner)(
        authority_a(), "merchant.csv", "text/csv", content
    )

    assert scan_calls == [content]
    assert preview.status == "needs_correction"
    assert preview.apply_enabled is False
    assert preview.counts.model_dump() == {
        "total": 3,
        "valid": 2,
        "errors": 1,
        "new": 1,
        "changes": 0,
        "conflicts": 0,
        "unchanged": 1,
    }
    report = database_error_reporter(migrated_database)(authority_a(), preview.preview_id)
    assert report.startswith(b"row_number,column,error_code,message\n")
    assert b"-1" not in report

    with pytest.raises(ImportRejected):
        database_error_reporter(migrated_database)(authority_b(), preview.preview_id)

    with tenant_transaction(migrated_database, authority_a()) as connection:
        stored = connection.execute(
            text("SELECT status, content_sha256 FROM inventory_import_previews WHERE id = :id"),
            {"id": preview.preview_id},
        ).one()
        assert stored.status == "needs_correction"
        assert len(stored.content_sha256) == 64
        error_count = connection.execute(
            text("SELECT COUNT(*) FROM inventory_import_errors")
        ).scalar_one()
        assert error_count == 1
        assert connection.execute(text("SELECT COUNT(*) FROM products")).scalar_one() == 1
        balance_count = connection.execute(
            text("SELECT COUNT(*) FROM inventory_balances")
        ).scalar_one()
        assert balance_count == 2


def test_runtime_cannot_mutate_preview_metadata_or_forge_tenant(migrated_database):
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(text("DELETE FROM inventory_import_previews"))

    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(
                text("""
                    INSERT INTO inventory_import_previews
                        (id, tenant_id, membership_id, original_filename,
                         content_sha256, byte_size, status, total_rows, valid_rows,
                         error_rows, new_rows, change_rows, conflict_rows,
                         unchanged_rows, expires_at)
                    VALUES
                        (:id, :tenant_b, :membership_b, 'forged.csv', :digest,
                         1, 'ready', 0, 0, 0, 0, 0, 0, 0,
                         CURRENT_TIMESTAMP + INTERVAL '1 hour')
                """),
                {
                    "id": UUID("30000000-0000-0000-0000-000000000099"),
                    "tenant_b": TENANT_B,
                    "membership_b": MEMBERSHIP_B,
                    "digest": "0" * 64,
                },
            )


def test_revocation_and_permission_version_take_effect(migrated_database):
    with migrated_database.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET permission_version = 2 WHERE id = :id"),
            {"id": MEMBERSHIP_A},
        )
    with tenant_transaction(migrated_database, authority_a(permission_version=1)) as connection:
        assert connection.execute(text("SELECT id FROM locations")).all() == []
    with tenant_transaction(migrated_database, authority_a(permission_version=2)) as connection:
        assert connection.execute(text("SELECT id FROM locations")).scalars().all() == [LOCATION_A]

    with migrated_database.begin() as connection:
        connection.execute(
            text("UPDATE memberships SET status = 'revoked' WHERE id = :id"),
            {"id": MEMBERSHIP_A},
        )
    with tenant_transaction(migrated_database, authority_a(permission_version=2)) as connection:
        assert connection.execute(text("SELECT id FROM locations")).all() == []


def test_persistent_auth_lookup_rechecks_tenant_membership_and_session_cutoff(
    migrated_database,
):
    issued_at = datetime.now(timezone.utc).replace(microsecond=0)
    identity = VerifiedIdentity(
        "https://identity.example",
        "user-a",
        issued_at,
        issued_at + timedelta(minutes=10),
    )
    resolve = persistent_authority_resolver(migrated_database)
    authority = resolve(identity, str(TENANT_A))
    assert authority == authority_a()

    with pytest.raises(AuthorizationDenied):
        resolve(identity, str(TENANT_B))

    with migrated_database.begin() as connection:
        connection.execute(text("""
            UPDATE identities
            SET tokens_valid_after = :cutoff
            WHERE id = :id
        """), {"cutoff": issued_at + timedelta(seconds=1), "id": IDENTITY_A})
    with pytest.raises(AuthorizationDenied):
        resolve(identity, str(TENANT_A))

    with migrated_database.begin() as connection:
        connection.execute(text("""
            UPDATE identities
            SET status = 'revoked', tokens_valid_after = NULL
            WHERE id = :identity_id
        """), {"identity_id": IDENTITY_A})
    with pytest.raises(AuthorizationDenied):
        resolve(identity, str(TENANT_A))

    with migrated_database.begin() as connection:
        connection.execute(text("""
            UPDATE identities SET status = 'active' WHERE id = :identity_id
        """), {"identity_id": IDENTITY_A})
        connection.execute(text("""
            UPDATE memberships
            SET status = 'revoked'
            WHERE id = :membership_id
        """), {"membership_id": MEMBERSHIP_A})
    with pytest.raises(AuthorizationDenied):
        resolve(identity, str(TENANT_A))


def test_agent_proposals_are_tenant_isolated_and_execute_once(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected

    store = DatabaseProposalStore(migrated_database)
    proposal = store.propose(
        authority_a(), "task_manager", "create_task",
        {"title": "Call courier about dispatch", "priority": "high", "category": "operations"},
    )
    assert proposal.status == "pending"
    # Proposing the identical payload again is idempotent.
    assert store.propose(
        authority_a(), "task_manager", "create_task",
        {"title": "Call courier about dispatch", "priority": "high", "category": "operations"},
    ).id == proposal.id

    assert store.list_pending(authority_b()) == []
    with pytest.raises(ProposalRejected):
        store.approve(authority_b(), proposal.id, "test-correlation")

    approved = store.approve(authority_a(), proposal.id, "test-correlation")
    assert approved.status == "succeeded" and approved.result["task_key"].startswith("AGT-")
    with pytest.raises(ProposalRejected):
        store.reject(authority_a(), proposal.id, "test-correlation")

    with tenant_transaction(migrated_database, authority_a()) as connection:
        titles = connection.execute(text("SELECT title FROM tasks")).scalars().all()
        events = connection.execute(text(
            "SELECT event_type FROM audit_events WHERE target_id = :id ORDER BY occurred_at"
        ), {"id": str(proposal.id)}).scalars().all()
    assert "Call courier about dispatch" in titles
    assert events == ["action.proposed", "action.executed"]
    with tenant_transaction(migrated_database, authority_b()) as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM tasks")).scalar_one() == 0
        assert connection.execute(text("SELECT COUNT(*) FROM action_proposals")).scalar_one() == 0


def test_an_expired_proposal_is_saved_as_expired_with_its_audit_event(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected

    start = datetime.now(timezone.utc)
    clock = {"now": start}
    store = DatabaseProposalStore(migrated_database, clock=lambda: clock["now"])
    proposal = store.propose(authority_a(), "task_manager", "create_task",
                             {"title": "Too late to approve", "category": "operations"})
    clock["now"] = start + timedelta(hours=2)
    for expected in ("Proposal expired", "status 'expired'"):
        with pytest.raises(ProposalRejected, match=expected):
            store.approve(authority_a(), proposal.id, "test-correlation")

    with tenant_transaction(migrated_database, authority_a()) as connection:
        status = connection.execute(
            text("SELECT status FROM action_proposals WHERE id = :id"), {"id": proposal.id}).scalar_one()
        events = connection.execute(
            text("SELECT event_type FROM audit_events WHERE target_id = :id ORDER BY occurred_at"),
            {"id": str(proposal.id)}).scalars().all()
        created = connection.execute(
            text("SELECT COUNT(*) FROM tasks WHERE title = 'Too late to approve'")).scalar_one()
    assert (status, created) == ("expired", 0)
    assert events == ["action.proposed", "action.expired"]


def test_approvals_and_activity_stay_in_the_members_own_domain(migrated_database):
    from backend.app.actions import DatabaseProposalStore
    from backend.app.audit import database_audit_reader

    store = DatabaseProposalStore(migrated_database)
    read = database_audit_reader(migrated_database)
    task = store.propose(authority_a(), "task_manager", "create_task",
                         {"title": "Domain check task", "category": "operations"})
    draft = store.propose(authority_a(), "marketing_content", "save_draft",
                          {"kind": "content", "title": "Domain check draft", "body": "Eid offer text"})
    leave = store.propose(authority_a(), "hr", "request_leave",
                          {"employee_key": "EMP-001", "leave_type": "sick", "start_date": "2026-11-10",
                           "end_date": "2026-11-10", "days": 1})
    ids = {str(p.id) for p in (task, draft, leave)}
    # RLS checks the membership, not the role, so the same login can stand in for each role.
    seen = {
        role: replace(authority_a(), role=role)
        for role in (MerchantRole.OWNER, MerchantRole.ADMIN, MerchantRole.OPERATIONS, MerchantRole.GROWTH)
    }
    expected = {MerchantRole.OWNER: ids, MerchantRole.ADMIN: ids,
                MerchantRole.OPERATIONS: {str(task.id)}, MerchantRole.GROWTH: {str(draft.id)}}
    for role, authority in seen.items():
        assert {str(p.id) for p in store.list_pending(authority)} & ids == expected[role], role
        events = read(authority, 100, None).events
        assert {e.target_id for e in events} & ids == expected[role], role
        assert all(e.is_you for e in events)
    for role in (MerchantRole.FINANCE_VIEWER, MerchantRole.VIEWER):
        for call in (store.list_pending, lambda who: read(who, 10, None)):
            with pytest.raises(AuthorizationDenied):
                call(replace(authority_a(), role=role))

    # A domain role sees nothing about people, money settings or members.
    with tenant_transaction(migrated_database, authority_a()) as connection:
        for event in ("payment_settings.updated", "member.revoked", "workflow_rule.updated", "future.event"):
            connection.execute(text("""
                INSERT INTO audit_events (id, tenant_id, membership_id, identity_id, event_type,
                    target_type, target_id, outcome, correlation_id)
                VALUES (gen_random_uuid(), :t, :m, :i, :e, 'test', 'not-a-uuid', 'succeeded', 'test')
            """), {"t": TENANT_A, "m": MEMBERSHIP_A, "i": IDENTITY_A, "e": event})
    other = {e.event_type for e in read(seen[MerchantRole.OPERATIONS], 100, None).events
             if not e.event_type.startswith("action.")}
    assert other == {"workflow_rule.updated"}
    assert all(e.event_type.startswith("action.") for e in read(seen[MerchantRole.GROWTH], 100, None).events)
    assert "future.event" in {e.event_type for e in read(seen[MerchantRole.ADMIN], 100, None).events}

    # Emails are only for members who may see the member list.
    with migrated_database.begin() as connection:
        connection.execute(text("UPDATE memberships SET email = 'owner@shop.example' WHERE id = :m"),
                           {"m": MEMBERSHIP_A})
    assert read(seen[MerchantRole.OWNER], 1, None).events[0].actor_email == "owner@shop.example"
    assert read(seen[MerchantRole.OPERATIONS], 1, None).events[0].actor_email is None
    with migrated_database.begin() as connection:  # later tests expect no email on this member
        connection.execute(text("UPDATE memberships SET email = NULL WHERE id = :m"), {"m": MEMBERSHIP_A})

    # Paging returns every event once, newest first, even when many share one timestamp.
    everything = read(authority_a(), 100, None).events
    paged, cursor = [], None
    while True:
        page = read(authority_a(), 2, cursor)
        paged += page.events
        cursor = page.next_cursor
        if cursor is None:
            break
    assert [e.id for e in paged] == [e.id for e in everything]
    assert [e.occurred_at for e in paged] == sorted((e.occurred_at for e in paged), reverse=True)

    # Tenant B sees none of it, including when it guesses one of tenant A's cursors.
    assert not {e.id for e in read(authority_b(), 100, None).events} & {e.id for e in everything}
    assert read(authority_b(), 100, everything[0].id).events == []

    for proposal in (task, draft, leave):
        store.reject(authority_a(), proposal.id, "test-correlation")


def test_runtime_cannot_delete_proposals_or_write_memory(migrated_database):
    for statement in (
        "DELETE FROM action_proposals",
        "INSERT INTO customer_interactions (id) VALUES (gen_random_uuid())",
        "UPDATE tasks SET title = 'tampered'",
        "DELETE FROM tasks",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))


def _second_member_of_tenant_a(engine):
    """A second active member in tenant A (a staff account) for privacy tests."""
    identity = UUID("10000000-0000-0000-0000-0000000000a2")
    membership = UUID("10000000-0000-0000-0000-0000000000a3")
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO identities (id, issuer, subject, display_name)
            VALUES (:i, 'https://identity.example', 'user-a-staff', 'Staff A')
            ON CONFLICT (id) DO NOTHING
        """), {"i": identity})
        connection.execute(text("""
            INSERT INTO memberships (id, tenant_id, identity_id, role)
            VALUES (:m, :t, :i, 'operations') ON CONFLICT (id) DO NOTHING
        """), {"m": membership, "t": TENANT_A, "i": identity})
    return TenantAuthority(identity_id=str(identity), membership_id=str(membership),
                           tenant_id=str(TENANT_A), role=MerchantRole.OPERATIONS,
                           permission_version=1)


def test_conversations_are_private_to_each_member(migrated_database):
    from backend.app.conversations import ConversationNotFound, DatabaseConversationStore

    store = DatabaseConversationStore(migrated_database)
    cid = store.start(authority_a(), "finance", "Ajker sales koto?")
    store.append(authority_a(), cid, "Ajker sales koto?", "BDT 5,000.", {"mode": "ai"})
    store.append(authority_a(), cid, "Expense?", "BDT 800.", {"mode": "ai"})
    assert store.history(authority_a(), cid, "finance") == [
        {"role": "user", "content": "Ajker sales koto?"},
        {"role": "assistant", "content": "BDT 5,000."},
        {"role": "user", "content": "Expense?"},
        {"role": "assistant", "content": "BDT 800."},
    ]
    assert [c.id for c in store.list(authority_a(), "finance")] == [cid]

    staff = _second_member_of_tenant_a(migrated_database)
    assert store.list(staff, "finance") == []
    with pytest.raises(ConversationNotFound):
        store.get(staff, cid)
    with pytest.raises(ConversationNotFound):
        store.history(authority_b(), cid, "finance")
    with pytest.raises(ConversationNotFound):
        store.history(authority_a(), cid, "inventory")
    # Staff cannot write into the owner's conversation either.
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, staff) as connection:
            connection.execute(text("""
                INSERT INTO conversation_messages (id, tenant_id, membership_id, conversation_id, role, content)
                VALUES (gen_random_uuid(), :t, :m, :c, 'user', 'injected')
            """), {"t": TENANT_A, "m": MEMBERSHIP_A, "c": cid})


def test_drafts_can_be_archived_but_never_edited(migrated_database):
    from backend.app.actions import DatabaseProposalStore
    from backend.app.drafts import DatabaseDraftStore, DraftNotFound

    proposals = DatabaseProposalStore(migrated_database)
    proposal = proposals.propose(authority_a(), "social_media", "save_draft", {
        "kind": "social_post", "title": "Kurti launch", "body": "New Everyday Kurti now in stock."})
    proposals.approve(authority_a(), proposal.id, "test")

    drafts = DatabaseDraftStore(migrated_database)
    listed = drafts.list(authority_a(), None, False)
    assert [d.title for d in listed] == ["Kurti launch"]
    assert drafts.list(authority_b(), None, True) == []
    with pytest.raises(DraftNotFound):
        drafts.archive(authority_b(), listed[0].id)
    assert drafts.archive(authority_a(), listed[0].id).status == "archived"
    assert drafts.list(authority_a(), None, False) == []
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(text("UPDATE drafts SET body = 'tampered'"))


def test_product_sales_and_customer_value_from_order_lines(migrated_database):
    from backend.app.business_facts import (
        database_customer_value_reader,
        database_product_sales_reader,
    )

    customer = UUID("10000000-0000-0000-0000-0000000000c1")
    order = UUID("10000000-0000-0000-0000-0000000000d1")
    with migrated_database.begin() as connection:
        connection.execute(text("""
            INSERT INTO customers (id, tenant_id, customer_key, display_name,
                                   source_reference, source_version, observed_at)
            VALUES (:c, :t, 'SALES-CUST-1', 'Sales Customer', 'test', 'v1', CURRENT_TIMESTAMP)
        """), {"c": customer, "t": TENANT_A})
        connection.execute(text("""
            INSERT INTO orders (id, tenant_id, customer_id, order_key, order_date, status,
                                total_amount_minor, amount_received_minor,
                                source_reference, source_version, observed_at)
            VALUES (:o, :t, :c, 'SALES-ORD-1', DATE '2026-11-01', 'delivered', 250000, 250000,
                    'test', 'v1', CURRENT_TIMESTAMP)
        """), {"o": order, "t": TENANT_A, "c": customer})
        connection.execute(text("""
            INSERT INTO order_items (id, tenant_id, order_id, line_no, variant_id, sku, product_name,
                                     variant_name, quantity, unit_price_minor, line_total_minor,
                                     source_reference, source_version)
            VALUES (gen_random_uuid(), :t, :o, 1, :v, 'A-SHIRT-M', 'Tenant A Shirt', 'Medium',
                    2, 125000, 250000, 'test', 'v1')
        """), {"t": TENANT_A, "o": order, "v": VARIANT_A})
        with pytest.raises(DBAPIError):
            with connection.begin_nested():
                connection.execute(text("""
                    INSERT INTO order_items (id, tenant_id, order_id, line_no, sku, product_name,
                                             variant_name, quantity, unit_price_minor, line_total_minor,
                                             source_reference, source_version)
                    VALUES (gen_random_uuid(), :t, :o, 2, 'A-SHIRT-M', 'x', 'x', 1, 100, 999, 'test', 'v1')
                """), {"t": TENANT_A, "o": order})

    sales = database_product_sales_reader(migrated_database)(
        authority_a(), date(2026, 10, 3), date(2026, 11, 1))
    assert [(r.sku, r.units_sold, r.revenue_bdt, r.current_stock) for r in sales.best_sellers] == [
        ("A-SHIRT-M", 2, 2500, 3)]
    assert [m.sku for m in sales.slow_movers] == ["A-SHIRT-L"]

    value = database_customer_value_reader(migrated_database)(
        authority_a(), date(2026, 8, 4), date(2026, 11, 1))
    assert [(c.customer_key, c.revenue_bdt, c.skus) for c in value.customers] == [
        ("SALES-CUST-1", 2500, ["A-SHIRT-M"])]

    other = database_product_sales_reader(migrated_database)(
        authority_b(), date(2026, 10, 3), date(2026, 11, 1))
    assert other.best_sellers == [] and [m.sku for m in other.slow_movers] == ["B-SHOE-42"]
    with tenant_transaction(migrated_database, authority_b()) as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM order_items")).scalar_one() == 0
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(text("DELETE FROM order_items"))


def test_business_profile_is_tenant_isolated_and_owner_editable(migrated_database):
    from backend.app.business_profile import BusinessProfileInput, DatabaseProfileStore

    profiles = DatabaseProfileStore(migrated_database)
    assert profiles.get(authority_a()) is None
    saved = profiles.save(authority_a(), BusinessProfileInput(
        shop_name="Shop A", channels=["facebook"], delivery_info="Dhaka 1 day"), "corr-1")
    assert saved.channels == ["facebook"] and saved.updated_at is not None
    again = profiles.save(authority_a(), BusinessProfileInput(shop_name="Shop A2"), "corr-2")
    assert again.shop_name == "Shop A2"
    assert profiles.get(authority_b()) is None
    staff = _second_member_of_tenant_a(migrated_database)
    assert profiles.get(staff).shop_name == "Shop A2"
    with pytest.raises(AuthorizationDenied):
        profiles.save(staff, BusinessProfileInput(shop_name="Hijack"), "corr-3")

    with tenant_transaction(migrated_database, authority_a()) as connection:
        assert connection.execute(text(
            "SELECT COUNT(*) FROM audit_events WHERE event_type = 'business_profile.updated'"
        )).scalar_one() == 2
    with tenant_transaction(migrated_database, authority_b()) as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM business_profiles")).scalar_one() == 0
        assert connection.execute(text(
            "UPDATE business_profiles SET shop_name = 'tampered'")).rowcount == 0
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_b()) as connection:
            connection.execute(text(
                "INSERT INTO business_profiles (tenant_id, shop_name) VALUES (:t, 'Forged')"
            ), {"t": TENANT_A})
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(text("DELETE FROM business_profiles"))


def test_approved_task_updates_change_only_open_tasks_in_own_tenant(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected

    store = DatabaseProposalStore(migrated_database)
    created = store.approve(authority_a(), store.propose(
        authority_a(), "task_manager", "create_task",
        {"title": "Pack Daraz orders", "assignee": "Rahim", "due_date": "2026-11-02"},
    ).id, "corr-create")
    key = created.result["task_key"]
    assert created.result["assignee"] == "Rahim" and created.result["due_date"] == "2026-11-02"

    reassign = store.propose(authority_a(), "task_manager", "update_task",
                             {"task_key": key, "change": "reassign", "assignee": "Nusrat"})
    with pytest.raises(ProposalRejected):
        store.approve(authority_b(), reassign.id, "corr-b")
    assert store.approve(authority_a(), reassign.id, "corr-1").result["assignee"] == "Nusrat"

    done = store.approve(authority_a(), store.propose(
        authority_a(), "task_manager", "update_task", {"task_key": key, "change": "complete"},
    ).id, "corr-2")
    assert done.result["status"] == "completed"

    # A completed task cannot be changed again; the proposal stays pending, nothing changes.
    again = store.propose(authority_a(), "task_manager", "update_task",
                          {"task_key": key, "change": "start"})
    with pytest.raises(ProposalRejected):
        store.approve(authority_a(), again.id, "corr-3")

    with tenant_transaction(migrated_database, authority_a()) as connection:
        row = connection.execute(text(
            "SELECT status, assignee, completed_at FROM tasks WHERE task_key = :k"), {"k": key}
        ).mappings().one()
    assert row["status"] == "completed" and row["assignee"] == "Nusrat"
    assert row["completed_at"] is not None

    # Tenant B cannot touch tenant A's task even with a valid key.
    other = store.propose(authority_b(), "task_manager", "update_task",
                          {"task_key": key, "change": "reassign", "assignee": "Mallory"})
    with pytest.raises(ProposalRejected):
        store.approve(authority_b(), other.id, "corr-4")


def test_approved_stock_adjustment_updates_balance_and_appends_movement(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected
    from backend.app.business_facts import database_stock_history_reader

    store = DatabaseProposalStore(migrated_database)
    restock = {"inventory_id": str(BALANCE_A), "sku": "A-SHIRT-M", "quantity_before": 3,
               "quantity_change": 10, "reason": "restock_received", "note": "Invoice 42"}
    proposal = store.propose(authority_a(), "inventory", "adjust_stock", restock)
    with pytest.raises(ProposalRejected):
        store.approve(authority_b(), proposal.id, "corr-b")
    result = store.approve(authority_a(), proposal.id, "corr-1").result
    assert result["quantity_before"] == 3 and result["quantity_after"] == 13

    with tenant_transaction(migrated_database, authority_a()) as connection:
        balance = connection.execute(text(
            "SELECT quantity, record_version FROM inventory_balances WHERE id = :id"),
            {"id": BALANCE_A}).mappings().one()
        movement = connection.execute(text(
            "SELECT quantity_before, quantity_delta, quantity_after, actor_type, membership_id, "
            "reason, idempotency_key FROM inventory_movements WHERE balance_id = :id"),
            {"id": BALANCE_A}).mappings().one()
    assert balance["quantity"] == 13 and balance["record_version"] == 2
    assert (movement["quantity_before"], movement["quantity_delta"], movement["quantity_after"]) == (3, 10, 13)
    assert movement["actor_type"] == "member" and movement["membership_id"] == MEMBERSHIP_A
    assert movement["reason"] == "Restock received: Invoice 42"
    assert movement["idempotency_key"] == f"proposal:{proposal.id}"

    history = database_stock_history_reader(migrated_database)(authority_a(), "a-shirt-m", 10)
    assert [(m.quantity_change, m.via_agent) for m in history] == [(10, True)]
    assert database_stock_history_reader(migrated_database)(authority_b(), "A-SHIRT-M", 10) == []

    # A proposal made against stale stock is refused at approval; nothing changes.
    stale = store.propose(authority_a(), "inventory", "adjust_stock",
                          {**restock, "quantity_change": 2, "note": "late"})
    with pytest.raises(ProposalRejected, match="changed from 3 to 13"):
        store.approve(authority_a(), stale.id, "corr-2")

    # Tenant B cannot adjust tenant A's balance even with its id.
    forged = store.propose(authority_b(), "inventory", "adjust_stock",
                           {**restock, "quantity_before": 13, "quantity_change": -13,
                            "reason": "lost"})
    with pytest.raises(ProposalRejected, match="not found"):
        store.approve(authority_b(), forged.id, "corr-3")

    for statement in (
        "UPDATE product_variants SET base_price_minor = 0",
        "UPDATE inventory_movements SET quantity_delta = 1",
        "DELETE FROM inventory_movements",
        "DELETE FROM inventory_balances",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))
    with tenant_transaction(migrated_database, authority_a()) as connection:
        assert connection.execute(text(
            "SELECT quantity FROM inventory_balances WHERE id = :id"), {"id": BALANCE_A}
        ).scalar_one() == 13


def test_workflow_rules_are_tenant_isolated_and_change_by_settings_or_approval(migrated_database):
    from backend.app.actions import DatabaseProposalStore
    from backend.app.workflows import DatabaseWorkflowStore, WorkflowRuleInvalid

    rules = DatabaseWorkflowStore(migrated_database)
    assert [r.enabled for r in rules.list(authority_a())] == [False, False, False, False]
    saved = rules.save(authority_a(), "inactive_winback", True, {"days": 45}, "corr-1")
    assert saved.enabled and saved.params == {"days": 45}
    with pytest.raises(WorkflowRuleInvalid):
        rules.save(authority_a(), "inactive_winback", True, {"days": 2}, "corr-2")
    assert [r.enabled for r in rules.list(authority_b())] == [False, False, False, False]

    store = DatabaseProposalStore(migrated_database)
    proposal = store.propose(authority_a(), "workflow", "set_workflow_rule",
                             {"rule_type": "unpaid_reminder", "enabled": True,
                              "params": {"min_days": 7}})
    assert not next(r for r in rules.list(authority_a()) if r.rule_type == "unpaid_reminder").enabled
    assert store.approve(authority_a(), proposal.id, "corr-3").result["enabled"] is True
    rules.record_run(authority_a(), {"unpaid_reminder": "1 unpaid order"})
    unpaid = next(r for r in rules.list(authority_a()) if r.rule_type == "unpaid_reminder")
    assert unpaid.enabled and unpaid.params == {"min_days": 7}
    assert unpaid.last_run_summary == "1 unpaid order" and unpaid.last_run_at is not None

    with tenant_transaction(migrated_database, authority_b()) as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM workflow_rules")).scalar_one() == 0
        assert connection.execute(text(
            "UPDATE workflow_rules SET enabled = false")).rowcount == 0
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_b()) as connection:
            connection.execute(text(
                "INSERT INTO workflow_rules (tenant_id, rule_type, enabled) "
                "VALUES (:t, 'low_stock_task', true)"), {"t": TENANT_A})
    for statement in (
        "DELETE FROM workflow_rules",
        "INSERT INTO workflow_rules (tenant_id, rule_type) VALUES "
        "(NULLIF(current_setting('app.tenant_id', true), '')::uuid, 'run_shell')",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))


def test_suppliers_are_read_only_and_purchase_drafts_are_checked_and_isolated(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected
    from backend.app.procurement import DatabasePurchaseDraftStore, database_supplier_reader

    supplier_a = UUID("10000000-0000-0000-0000-0000000000e1")
    supplier_b = UUID("20000000-0000-0000-0000-0000000000e1")
    with migrated_database.begin() as connection:
        for supplier, tenant, key, variant in ((supplier_a, TENANT_A, "SUP-A", VARIANT_A),
                                               (supplier_b, TENANT_B, "SUP-B", VARIANT_B)):
            connection.execute(text(
                "INSERT INTO suppliers (id, tenant_id, supplier_key, name, lead_time_days) "
                "VALUES (:id, :t, :k, :k, 3)"), {"id": supplier, "t": tenant, "k": key})
            connection.execute(text(
                "INSERT INTO supplier_products (tenant_id, supplier_id, variant_id, unit_cost_minor, "
                "min_order_qty, preferred) VALUES (:t, :s, :v, 50000, 1, true)"),
                {"t": tenant, "s": supplier, "v": variant})

    seen = database_supplier_reader(migrated_database)(authority_a())
    assert [(s.supplier_key, [p.sku for p in s.products]) for s in seen] == [("SUP-A", ["A-SHIRT-M"])]

    store = DatabaseProposalStore(migrated_database)
    order = {"supplier_key": "SUP-A", "supplier_name": "SUP-A",
             "lines": [{"sku": "A-SHIRT-M", "quantity": 10, "unit_cost_minor": 50000}],
             "total_minor": 500000, "note": "test"}
    result = store.approve(authority_a(), store.propose(
        authority_a(), "procurement", "draft_purchase_order", order).id, "corr-1").result
    assert result["po_key"].startswith("PO-") and result["total_bdt"] == 5000

    drafts = DatabasePurchaseDraftStore(migrated_database)
    listed = drafts.list(authority_a(), False)
    assert [(d.po_key, d.total_minor, [(l.sku, l.quantity, l.line_total_minor) for l in d.lines])
            for d in listed] == [(result["po_key"], 500000, [("A-SHIRT-M", 10, 500000)])]
    assert drafts.list(authority_b(), True) == []
    assert drafts.archive(authority_a(), listed[0].id).status == "archived"

    # Costs changed after proposing: approval refuses and nothing is saved.
    stale = store.propose(authority_a(), "procurement", "draft_purchase_order", {**order, "note": "late"})
    with migrated_database.begin() as connection:
        connection.execute(text("UPDATE supplier_products SET unit_cost_minor = 55000 "
                                "WHERE supplier_id = :s"), {"s": supplier_a})
    with pytest.raises(ProposalRejected, match="cost changed"):
        store.approve(authority_a(), stale.id, "corr-2")
    # Tenant B cannot draft against tenant A's supplier.
    forged = store.propose(authority_b(), "procurement", "draft_purchase_order", order)
    with pytest.raises(ProposalRejected, match="not found"):
        store.approve(authority_b(), forged.id, "corr-3")
    assert len(drafts.list(authority_a(), True)) == 1

    for statement in (
        "UPDATE supplier_products SET unit_cost_minor = 1",
        "INSERT INTO suppliers (id, tenant_id, supplier_key, name) VALUES (gen_random_uuid(), "
        "NULLIF(current_setting('app.tenant_id', true), '')::uuid, 'SUP-X', 'Forged')",
        "UPDATE purchase_order_drafts SET total_minor = 1",
        "DELETE FROM purchase_order_draft_lines",
        "DELETE FROM purchase_order_drafts",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))


def test_bookings_are_checked_serialized_and_isolated(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected
    from backend.app.bookings import database_schedule_reader

    service_a = UUID("10000000-0000-0000-0000-0000000000f1")
    service_b = UUID("20000000-0000-0000-0000-0000000000f1")
    customer_a = UUID("10000000-0000-0000-0000-0000000000f2")
    with migrated_database.begin() as connection:
        for service, tenant, key in ((service_a, TENANT_A, "SVC-A"), (service_b, TENANT_B, "SVC-B")):
            connection.execute(text(
                "INSERT INTO services (id, tenant_id, service_key, name, duration_minutes) "
                "VALUES (:id, :t, :k, 'Fitting', 60)"), {"id": service, "t": tenant, "k": key})
        connection.execute(text("""
            INSERT INTO customers (id, tenant_id, customer_key, display_name,
                                   source_reference, source_version, observed_at)
            VALUES (:c, :t, 'BOOK-CUST-1', 'Booking Customer', 'test', 'v1', CURRENT_TIMESTAMP)
        """), {"c": customer_a, "t": TENANT_A})

    store = DatabaseProposalStore(migrated_database)
    booking = {"service_key": "SVC-A", "customer_key": "BOOK-CUST-1", "customer_name": "BOOK-CUST-1",
               "day": "2026-11-02", "start_time": "11:00", "duration_minutes": 60}
    booked = store.approve(authority_a(), store.propose(
        authority_a(), "appointment", "book_appointment", booking).id, "corr-1").result
    assert booked["appointment_key"].startswith("APT-")
    assert booked["customer"] == "Booking Customer" and booked["starts"] == "2026-11-02 11:00"

    read = database_schedule_reader(migrated_database)
    seen = read(authority_a(), date(2026, 11, 2), date(2026, 11, 2))
    assert [(a.appointment_key, a.customer_key, a.status) for a in seen.appointments] == [
        (booked["appointment_key"], "BOOK-CUST-1", "booked")]
    assert [s.service_key for s in seen.services] == ["SVC-A"]
    assert read(authority_b(), date(2026, 11, 1), date(2026, 11, 30)).appointments == []

    # An overlapping booking is refused at approval, even though it was valid when proposed.
    overlap = store.propose(authority_a(), "appointment", "book_appointment",
                            {**booking, "customer_key": None, "customer_name": "Walk-in",
                             "start_time": "11:30"})
    with pytest.raises(ProposalRejected, match="no longer free"):
        store.approve(authority_a(), overlap.id, "corr-2")
    # A changed service duration makes the proposal stale.
    stale = store.propose(authority_a(), "appointment", "book_appointment",
                          {**booking, "start_time": "15:00", "duration_minutes": 30})
    with pytest.raises(ProposalRejected, match="now takes 60 minutes"):
        store.approve(authority_a(), stale.id, "corr-3")
    # Tenant B cannot book tenant A's service.
    forged = store.propose(authority_b(), "appointment", "book_appointment",
                           {**booking, "customer_key": None, "customer_name": "Forged"})
    with pytest.raises(ProposalRejected, match="not found"):
        store.approve(authority_b(), forged.id, "corr-4")

    start = seen.appointments[0].starts_at.isoformat()
    move = {"appointment_key": booked["appointment_key"], "change": "reschedule",
            "starts_at_before": start, "duration_minutes": 60, "day": "2026-11-03",
            "start_time": "10:00"}
    moved = store.approve(authority_a(), store.propose(
        authority_a(), "appointment", "change_appointment", move).id, "corr-5").result
    assert moved["starts"] == "2026-11-03 10:00" and moved["ends"] == "11:00"
    # The same move again is stale: the appointment no longer starts at `start`.
    again = store.propose(authority_a(), "appointment", "change_appointment",
                          {**move, "start_time": "12:00"})
    with pytest.raises(ProposalRejected, match="was moved"):
        store.approve(authority_a(), again.id, "corr-6")
    moved_start = read(authority_a(), date(2026, 11, 3), date(2026, 11, 3)).appointments[0].starts_at
    cancel = {"appointment_key": booked["appointment_key"], "change": "cancel",
              "starts_at_before": moved_start.isoformat(), "duration_minutes": 60}
    cancelled = store.approve(authority_a(), store.propose(
        authority_a(), "appointment", "change_appointment", cancel).id, "corr-7").result
    assert cancelled["status"] == "cancelled" and cancelled["was"] == "2026-11-03 10:00"

    for statement in (
        "UPDATE appointments SET customer_name = 'Changed'",
        "UPDATE appointments SET service_id = service_id",
        "UPDATE services SET duration_minutes = 15",
        "INSERT INTO services (id, tenant_id, service_key, name, duration_minutes) VALUES "
        "(gen_random_uuid(), NULLIF(current_setting('app.tenant_id', true), '')::uuid, "
        "'SVC-X', 'Forged', 30)",
        "DELETE FROM appointments",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))


def test_payments_and_cost_prices_feed_cash_flow_and_profit_per_tenant(migrated_database):
    from backend.app.money import database_cash_flow_reader, database_profit_reader

    order_a = UUID("10000000-0000-0000-0000-0000000000a9")
    order_b = UUID("20000000-0000-0000-0000-0000000000a9")
    customer_a = UUID("10000000-0000-0000-0000-0000000000a8")
    customer_b = UUID("20000000-0000-0000-0000-0000000000a8")
    with migrated_database.begin() as connection:
        for tenant, customer, order, variant in ((TENANT_A, customer_a, order_a, VARIANT_A),
                                                 (TENANT_B, customer_b, order_b, VARIANT_B)):
            connection.execute(text("""
                INSERT INTO customers (id, tenant_id, customer_key, display_name,
                                       source_reference, source_version, observed_at)
                VALUES (:c, :t, 'MONEY-CUST', 'Money Customer', 'test', 'v1', CURRENT_TIMESTAMP)
            """), {"c": customer, "t": tenant})
            connection.execute(text("""
                INSERT INTO orders (id, tenant_id, customer_id, order_key, order_date, status,
                    total_amount_minor, amount_received_minor, source_reference, source_version,
                    observed_at)
                VALUES (:o, :t, :c, 'MONEY-ORD', DATE '2027-03-01', 'delivered', 300000, 200000,
                    'test', 'v1', CURRENT_TIMESTAMP)
            """), {"o": order, "t": tenant, "c": customer})
            connection.execute(text("""
                INSERT INTO order_items (id, tenant_id, order_id, line_no, variant_id, sku,
                    product_name, variant_name, quantity, unit_price_minor, line_total_minor,
                    source_reference, source_version)
                SELECT gen_random_uuid(), :t, :o, 1, v.id, v.sku, 'Shirt', 'M', 2, 150000, 300000,
                    'test', 'v1'
                FROM product_variants v WHERE v.id = :v
            """), {"t": tenant, "o": order, "v": variant})
            connection.execute(text(
                "UPDATE product_variants SET cost_price_minor = 60000 WHERE id = :v"), {"v": variant})
            for key, day, amount, method in (("MONEY-P1", "2027-03-01", 120000, "cash"),
                                             ("MONEY-P2", "2027-03-04", 80000, "bkash")):
                connection.execute(text("""
                    INSERT INTO payments (id, tenant_id, payment_key, order_id, paid_on,
                        amount_minor, method, source_reference, source_version)
                    VALUES (gen_random_uuid(), :t, :k, :o, CAST(:d AS date), :a, :m, 'test', 'v1')
                """), {"t": tenant, "k": key, "o": order, "d": day, "a": amount, "m": method})

    cash = database_cash_flow_reader(migrated_database)
    # Other tests' orders are dated 2026; anything they still owe is the baseline.
    baseline = cash(authority_a(), date(2027, 2, 1), date(2027, 2, 28)).receivable_at_end_bdt
    flow = cash(authority_a(), date(2027, 3, 1), date(2027, 3, 3))
    assert (flow.cash_in_bdt, flow.cash_in_by_method) == (1200, {"cash": 1200})
    assert flow.receivable_at_end_bdt - baseline == 1800
    later = cash(authority_a(), date(2027, 3, 1), date(2027, 3, 7))
    assert (later.cash_in_bdt, later.payment_count) == (2000, 2)
    assert later.receivable_at_end_bdt - baseline == 1000
    profit = database_profit_reader(migrated_database)(authority_a(), date(2027, 3, 1),
                                                         date(2027, 3, 31))
    assert (profit.revenue_bdt, profit.cost_of_goods_bdt, profit.gross_profit_bdt) == (3000, 1200, 1800)
    assert profit.lines_without_cost == 0 and profit.gross_margin_pct == 60.0
    # Tenant B's identical rows never leak into tenant A's totals (A saw exactly one order).
    assert database_cash_flow_reader(migrated_database)(
        authority_b(), date(2027, 3, 1), date(2027, 3, 7)).cash_in_bdt == 2000

    for statement in (
        "UPDATE payments SET amount_minor = 1",
        "DELETE FROM payments",
        "UPDATE product_variants SET cost_price_minor = 1",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))


def test_recording_a_payment_is_owner_approved_checked_and_isolated(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected
    from backend.app.authorization import AuthorizationDenied as Denied
    from backend.app.invoices import database_invoice_reader

    order = UUID("10000000-0000-0000-0000-0000000000b9")
    customer = UUID("10000000-0000-0000-0000-0000000000b8")
    with migrated_database.begin() as connection:
        connection.execute(text("""
            INSERT INTO customers (id, tenant_id, customer_key, display_name,
                                   source_reference, source_version, observed_at)
            VALUES (:c, :t, 'PAY-CUST', 'Paying Customer', 'test', 'v1', CURRENT_TIMESTAMP)
        """), {"c": customer, "t": TENANT_A})
        connection.execute(text("""
            INSERT INTO orders (id, tenant_id, customer_id, order_key, order_date, status,
                total_amount_minor, amount_received_minor, source_reference, source_version,
                observed_at)
            VALUES (:o, :t, :c, 'PAY-ORD', DATE '2027-04-01', 'delivered', 300000, 100000,
                'test', 'v1', CURRENT_TIMESTAMP)
        """), {"o": order, "t": TENANT_A, "c": customer})

    store = DatabaseProposalStore(migrated_database)
    payment = {"order_key": "PAY-ORD", "amount_minor": 150000, "method": "bkash",
               "paid_on": "2027-04-02", "outstanding_before_minor": 200000}
    proposal = store.propose(authority_a(), "invoice_payment", "record_payment", payment)
    # Operations staff can approve tasks and stock, but never money.
    operations = TenantAuthority(identity_id=str(IDENTITY_A), membership_id=str(MEMBERSHIP_A),
                                 tenant_id=str(TENANT_A), role=MerchantRole.OPERATIONS,
                                 permission_version=1)
    with pytest.raises(Denied):
        store.approve(operations, proposal.id, "corr-0")
    result = store.approve(authority_a(), proposal.id, "corr-1").result
    assert result["outstanding_after_bdt"] == 500 and result["status"] == "partly paid"

    invoice = database_invoice_reader(migrated_database)(authority_a(), "pay-ord")
    assert (invoice.total_bdt, invoice.received_bdt, invoice.outstanding_bdt) == (3000, 2500, 500)
    assert [(p.payment_key, p.amount_bdt, p.method) for p in invoice.payments] == [
        (result["payment_key"], 1500, "bkash")]
    assert invoice.customer_name == "Paying Customer"
    assert database_invoice_reader(migrated_database)(authority_b(), "PAY-ORD") is None

    # The same proposal body again is stale: BDT 500 is now owed, not 2,000.
    stale = store.propose(authority_a(), "invoice_payment", "record_payment",
                          {**payment, "amount_minor": 50000})
    with pytest.raises(ProposalRejected, match="now has BDT 500 outstanding"):
        store.approve(authority_a(), stale.id, "corr-2")
    # Tenant B cannot record money against tenant A's order.
    forged = store.propose(authority_b(), "invoice_payment", "record_payment", payment)
    with pytest.raises(ProposalRejected, match="not found"):
        store.approve(authority_b(), forged.id, "corr-3")
    final = store.propose(authority_a(), "invoice_payment", "record_payment",
                          {**payment, "amount_minor": 50000, "outstanding_before_minor": 50000})
    assert store.approve(authority_a(), final.id, "corr-4").result["status"] == "paid in full"

    for statement in (
        "UPDATE orders SET total_amount_minor = 1",
        "UPDATE orders SET status = 'cancelled'",
        "UPDATE orders SET amount_received_minor = total_amount_minor + 1",  # check constraint
        "UPDATE payments SET amount_minor = 1",
        "DELETE FROM payments",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))


def test_people_data_is_owner_admin_only_self_service_scoped_and_leave_checked(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected
    from backend.app.authorization import AuthorizationDenied as Denied
    from backend.app.people import (
        database_own_people_reader,
        database_people_reader,
        database_policy_reader,
    )

    employee_a = UUID("10000000-0000-0000-0000-0000000000c1")
    other_a = UUID("10000000-0000-0000-0000-0000000000c2")
    employee_b = UUID("20000000-0000-0000-0000-0000000000c1")
    with migrated_database.begin() as connection:
        for employee, tenant, key, name, membership in (
            (employee_a, TENANT_A, "EMP-A1", "Linked Staff", MEMBERSHIP_A),
            (other_a, TENANT_A, "EMP-A2", "Other Staff", None),
            (employee_b, TENANT_B, "EMP-B1", "Tenant B Staff", MEMBERSHIP_B),
        ):
            connection.execute(text("""
                INSERT INTO employees (id, tenant_id, employee_key, name, role_title, joined_on,
                    annual_leave_days, membership_id)
                VALUES (:id, :t, :k, :n, 'Staff', DATE '2026-01-01', 5, :m)
            """), {"id": employee, "t": tenant, "k": key, "n": name, "m": membership})
        connection.execute(text("""
            INSERT INTO attendance (tenant_id, employee_id, work_date, status, check_in)
            VALUES (:t, :e, DATE '2026-11-01', 'late', TIME '10:30')
        """), {"t": TENANT_A, "e": employee_a})
        connection.execute(text("""
            INSERT INTO hr_policies (tenant_id, policy_text)
            VALUES (:t, 'Staff start at 10:00. Annual leave is 5 days.')
        """), {"t": TENANT_A})

    people = database_people_reader(migrated_database)
    seen = people(authority_a(), date(2026, 11, 1), date(2026, 11, 1))
    assert [e.employee_key for e in seen.employees] == ["EMP-A1", "EMP-A2"]
    assert [(r.employee_key, r.status) for r in seen.attendance] == [("EMP-A1", "late")]
    assert [e.employee_key for e in people(authority_b(), date(2026, 11, 1),
                                           date(2026, 11, 1)).employees] == ["EMP-B1"]
    viewer = TenantAuthority(identity_id=str(IDENTITY_A), membership_id=str(MEMBERSHIP_A),
                             tenant_id=str(TENANT_A), role=MerchantRole.VIEWER, permission_version=1)
    with pytest.raises(Denied):
        people(viewer, date(2026, 11, 1), date(2026, 11, 1))
    own = database_own_people_reader(migrated_database)(viewer, date(2026, 11, 1), date(2026, 11, 1))
    assert [e.employee_key for e in own.employees] == ["EMP-A1"]  # never EMP-A2
    assert database_policy_reader(migrated_database)(viewer).startswith("Staff start at 10:00")
    assert database_policy_reader(migrated_database)(authority_b()) is None

    store = DatabaseProposalStore(migrated_database)
    leave = {"employee_key": "EMP-A1", "leave_type": "annual", "start_date": "2026-11-10",
             "end_date": "2026-11-12", "days": 3}
    proposal = store.propose(viewer, "employee_assistant", "request_leave", leave)
    with pytest.raises(Denied):
        store.approve(viewer, proposal.id, "corr-0")  # staff cannot approve their own leave
    result = store.approve(authority_a(), proposal.id, "corr-1").result
    assert result["status"] == "approved" and result["annual_remaining_after"] == 2
    overlap = store.propose(authority_a(), "hr", "request_leave",
                            {**leave, "leave_type": "sick", "start_date": "2026-11-12",
                             "end_date": "2026-11-12", "days": 1})
    with pytest.raises(ProposalRejected, match="already has approved leave"):
        store.approve(authority_a(), overlap.id, "corr-2")
    over = store.propose(authority_a(), "hr", "request_leave",
                         {**leave, "start_date": "2026-12-01", "end_date": "2026-12-03"})
    with pytest.raises(ProposalRejected, match="2 annual leave day"):
        store.approve(authority_a(), over.id, "corr-3")
    forged = store.propose(authority_b(), "hr", "request_leave", leave)
    with pytest.raises(ProposalRejected, match="not found"):
        store.approve(authority_b(), forged.id, "corr-4")

    for statement in (
        "UPDATE employees SET annual_leave_days = 60",
        "UPDATE employees SET name = 'Forged Name'",  # only membership_id is writable (0021)
        "INSERT INTO attendance (tenant_id, employee_id, work_date, status) SELECT tenant_id, id, "
        "DATE '2026-11-02', 'present' FROM employees LIMIT 1",
        "UPDATE leave_requests SET status = 'cancelled'",
        "DELETE FROM leave_requests",
        "UPDATE hr_policies SET policy_text = 'Forged policy text that is long enough'",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))


def test_hiring_data_is_read_only_owner_admin_and_isolated(migrated_database):
    from backend.app.authorization import AuthorizationDenied as Denied
    from backend.app.hiring import database_hiring_reader

    opening_a = UUID("10000000-0000-0000-0000-0000000000d1")
    opening_b = UUID("20000000-0000-0000-0000-0000000000d1")
    with migrated_database.begin() as connection:
        for opening, tenant, key in ((opening_a, TENANT_A, "JOB-A"), (opening_b, TENANT_B, "JOB-B")):
            connection.execute(text("""
                INSERT INTO job_openings (id, tenant_id, opening_key, title, employment_type,
                    requirements, opened_on)
                VALUES (:id, :t, :k, 'Sales assistant', 'full_time', 'Bangla, cash handling',
                    DATE '2026-10-20')
            """), {"id": opening, "t": tenant, "k": key})
            connection.execute(text("""
                INSERT INTO applicants (id, tenant_id, applicant_key, opening_id, name, source,
                    applied_on, stage, skills)
                VALUES (gen_random_uuid(), :t, :k, :o, 'Applicant Test', 'facebook',
                    DATE '2026-10-21', 'interview', 'Bangla')
            """), {"t": tenant, "k": f"APP-{key}", "o": opening})

    read = database_hiring_reader(migrated_database)
    seen = read(authority_a())
    assert [o.opening_key for o in seen.openings] == ["JOB-A"]
    assert [(a.applicant_key, a.opening_key) for a in seen.applicants] == [("APP-JOB-A", "JOB-A")]
    assert [o.opening_key for o in read(authority_b()).openings] == ["JOB-B"]
    viewer = TenantAuthority(identity_id=str(IDENTITY_A), membership_id=str(MEMBERSHIP_A),
                             tenant_id=str(TENANT_A), role=MerchantRole.VIEWER, permission_version=1)
    with pytest.raises(Denied):
        read(viewer)

    for statement in (
        "UPDATE applicants SET stage = 'hired'",
        "UPDATE job_openings SET status = 'closed'",
        "DELETE FROM applicants",
        "INSERT INTO applicants (id, tenant_id, applicant_key, opening_id, name, source, applied_on) "
        "SELECT gen_random_uuid(), tenant_id, 'APP-X', id, 'Forged', 'other', CURRENT_DATE "
        "FROM job_openings LIMIT 1",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))


def test_task_history_reader_uses_shop_dates_owner_admin_and_isolation(migrated_database):
    from backend.app.authorization import AuthorizationDenied as Denied
    from backend.app.performance import database_task_history_reader

    rows = (
        (TENANT_A, "TASK-PA1", "completed", "2026-10-10", "2026-10-10T17:30:00+00:00"),  # 23:30 Dhaka
        (TENANT_A, "TASK-PA2", "completed", "2026-10-01", "2026-10-01T10:00:00+06:00"),  # before window
        (TENANT_A, "TASK-PA3", "pending", "2026-10-30", None),
        (TENANT_B, "TASK-PB1", "completed", "2026-10-12", "2026-10-12T10:00:00+06:00"),
    )
    with migrated_database.begin() as connection:
        for tenant, key, status, due, done in rows:
            connection.execute(text("""
                INSERT INTO tasks (id, tenant_id, task_key, title, category, priority, status,
                    assignee, due_date, completed_at, source_reference, source_version, observed_at)
                VALUES (gen_random_uuid(), :t, :k, 'History task', 'operations', 'medium', :s,
                    'Rahim', CAST(:due AS date), CAST(:done AS timestamptz), 'test', 'v1',
                    CURRENT_TIMESTAMP)
            """), {"t": tenant, "k": key, "s": status, "due": due, "done": done})

    read = database_task_history_reader(migrated_database)
    seen = read(authority_a(), date(2026, 10, 3), date(2026, 11, 1))
    keys = [t.task_key for t in seen if t.task_key.startswith("TASK-P")]
    assert keys == ["TASK-PA1", "TASK-PA3"]
    early = read(authority_a(), date(2026, 10, 11), date(2026, 11, 1))
    assert "TASK-PA1" not in [t.task_key for t in early]  # completed on 10 October, shop time
    assert [t.task_key for t in read(authority_b(), date(2026, 10, 3), date(2026, 11, 1))
            if t.task_key.startswith("TASK-P")] == ["TASK-PB1"]
    viewer = TenantAuthority(identity_id=str(IDENTITY_A), membership_id=str(MEMBERSHIP_A),
                             tenant_id=str(TENANT_A), role=MerchantRole.VIEWER, permission_version=1)
    with pytest.raises(Denied):
        read(viewer, date(2026, 10, 3), date(2026, 11, 1))


IMPORT_HEADER = ("product_name,variant_name,sku,location_code,location_name,quantity,"
                 "low_stock_threshold,variant_options,base_price_bdt,expected_record_version\n")


def _import_preview(engine, rows: list[str], name: str = "stock.csv"):
    from backend.app.import_policy import check_csv_content

    return database_import_previewer(engine, check_csv_content)(
        authority_a(), name, "text/csv", (IMPORT_HEADER + "".join(rows)).encode())


def _balance(engine, sku: str):
    with tenant_transaction(engine, authority_a()) as connection:
        return dict(connection.execute(text("""
            SELECT b.quantity, b.low_stock_threshold, b.record_version, v.base_price_minor
            FROM inventory_balances b JOIN product_variants v ON v.id = b.variant_id
            WHERE v.sku = :sku
        """), {"sku": sku}).mappings().one())


def test_csv_import_apply_is_approved_checked_once_and_isolated(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected
    from backend.app.authorization import Permission
    from backend.app.inventory_import import database_import_apply_planner

    engine, store = migrated_database, DatabaseProposalStore(migrated_database)
    planner = database_import_apply_planner(engine)
    shirt, large = _balance(engine, "A-SHIRT-M"), _balance(engine, "A-SHIRT-L")
    new_quantity = shirt["quantity"] + 4
    preview = _import_preview(engine, [
        # Quantity and threshold change; the lower price is shown but never applied.
        f"Tenant A Shirt,Medium,A-SHIRT-M,DHAKA-A,Tenant A Warehouse,{new_quantity},1,{{}},999.00,\n",
        f"Tenant A Shirt,Large,A-SHIRT-L,DHAKA-A,Tenant A Warehouse,{large['quantity']},"
        f"{large['low_stock_threshold']},{{}},,\n",
        "Import Cap,Default,A-CAP-NEW,DHAKA-A,Tenant A Warehouse,5,1,{},450.00,\n",
    ])
    assert (preview.status, preview.apply_enabled, preview.price_differences) == ("ready", True, 1)
    assert (preview.counts.new, preview.counts.changes, preview.counts.unchanged) == (1, 1, 1)
    with pytest.raises(ImportRejected):
        planner(authority_b(), preview.preview_id)
    with tenant_transaction(engine, authority_b()) as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM inventory_import_rows")).scalar_one() == 0

    payload = planner(authority_a(), preview.preview_id)
    assert payload["new_rows"] == 1 and payload["price_differences"] == 1
    proposal = store.propose(authority_a(), "inventory", "apply_inventory_import", payload,
                             required=Permission.INVENTORY_IMPORT)
    with pytest.raises(ProposalRejected):
        store.approve(authority_b(), proposal.id, "corr-b")
    result = store.approve(authority_a(), proposal.id, "corr-import").result
    assert {k: result[k] for k in ("products_created", "variants_created", "balances_created",
                                   "balances_updated", "movements", "price_differences_ignored")} == {
        "products_created": 1, "variants_created": 1, "balances_created": 1,
        "balances_updated": 1, "movements": 2, "price_differences_ignored": 1}

    after = _balance(engine, "A-SHIRT-M")
    assert (after["quantity"], after["low_stock_threshold"]) == (new_quantity, 1)
    assert after["base_price_minor"] == shirt["base_price_minor"]  # import never changes prices
    assert after["record_version"] == shirt["record_version"] + 1
    assert _balance(engine, "A-SHIRT-L") == large
    cap = _balance(engine, "A-CAP-NEW")
    assert (cap["quantity"], cap["base_price_minor"]) == (5, 45000)
    reference = f"import:{preview.preview_id}"
    with tenant_transaction(engine, authority_a()) as connection:
        moves = connection.execute(text(
            "SELECT quantity_delta, idempotency_key FROM inventory_movements "
            "WHERE source_reference = :ref ORDER BY idempotency_key"), {"ref": reference}).all()
    assert [m.quantity_delta for m in moves] == [4, 5]
    with tenant_transaction(engine, authority_b()) as connection:
        assert connection.execute(text(
            "SELECT COUNT(*) FROM product_variants WHERE sku = 'A-CAP-NEW'")).scalar_one() == 0

    # Approving again is a no-op; a preview is applied at most once.
    assert store.approve(authority_a(), proposal.id, "corr-again").status == "succeeded"
    with pytest.raises(ImportRejected, match="already applied"):
        planner(authority_a(), preview.preview_id)
    replay = store.propose(authority_a(), "inventory", "apply_inventory_import",
                           {**payload, "unchanged_rows": payload["unchanged_rows"] + 1},
                           required=Permission.INVENTORY_IMPORT)
    with pytest.raises(ProposalRejected, match="already applied"):
        store.approve(authority_a(), replay.id, "corr-replay")

    # Stock that moved after the preview stops the whole apply.
    current = _balance(engine, "A-SHIRT-L")
    stale = _import_preview(engine, [
        f"Tenant A Shirt,Large,A-SHIRT-L,DHAKA-A,Tenant A Warehouse,{current['quantity'] + 1},"
        f"{current['low_stock_threshold']},{{}},,\n",
        "Import Hat,Default,A-HAT-NEW,DHAKA-A,Tenant A Warehouse,2,1,{},,\n",
    ])
    stale_proposal = store.propose(authority_a(), "inventory", "apply_inventory_import",
                                   planner(authority_a(), stale.preview_id),
                                   required=Permission.INVENTORY_IMPORT)
    with migrated_database.begin() as connection:
        connection.execute(text("UPDATE inventory_balances SET record_version = record_version + 1 "
                                "WHERE id = :id"), {"id": BALANCE_A_2})
    with pytest.raises(ProposalRejected, match="changed since the preview"):
        store.approve(authority_a(), stale_proposal.id, "corr-stale")
    assert _balance(engine, "A-SHIRT-L")["quantity"] == current["quantity"]
    with tenant_transaction(engine, authority_a()) as connection:
        assert connection.execute(text(
            "SELECT COUNT(*) FROM product_variants WHERE sku = 'A-HAT-NEW'")).scalar_one() == 0

    # A location the shop does not have is refused; locations are never created by import.
    nowhere = _import_preview(engine, ["Import Bag,Default,A-BAG-NEW,NOWHERE,Somewhere,3,1,{},,\n"])
    bad = store.propose(authority_a(), "inventory", "apply_inventory_import",
                        planner(authority_a(), nowhere.preview_id), required=Permission.INVENTORY_IMPORT)
    with pytest.raises(ProposalRejected, match="location code does not exist"):
        store.approve(authority_a(), bad.id, "corr-location")

    # The app can still never create catalogue rows outside an import or change prices.
    for statement in (
        "INSERT INTO products (id, tenant_id, name, source_kind, observed_at) VALUES "
        "(gen_random_uuid(), '10000000-0000-0000-0000-000000000001', 'Manual', 'manual', CURRENT_TIMESTAMP)",
        "UPDATE product_variants SET base_price_minor = 1",
        "UPDATE inventory_import_rows SET quantity = 0",
        "DELETE FROM inventory_import_applications",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(engine, authority_a()) as connection:
                connection.execute(text(statement))


def test_pay_page_links_claims_and_recording_are_safe_and_isolated(migrated_database, monkeypatch):
    import json as jsonlib

    from backend.app.actions import DatabaseProposalStore
    from backend.app.authorization import AuthorizationDenied as Denied
    from backend.app.authorization import Permission
    from backend.app.pay_links import (
        ClaimInput,
        DatabaseClaimStore,
        DatabasePaymentSettingsStore,
        PaymentSettingsInput,
        PayRejected,
        database_pay_link_creator,
        database_public_pay,
        token_hash,
    )

    monkeypatch.setenv("BIZPILOT_PUBLIC_APP_URL", "https://app.example")
    engine = migrated_database
    customer = UUID("10000000-0000-0000-0000-0000000000c8")
    orders = {"PAYPAGE-ORD": UUID("10000000-0000-0000-0000-0000000000c9"),
              "PAYPAGE-ORD2": UUID("10000000-0000-0000-0000-0000000000ca")}
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO customers (id, tenant_id, customer_key, display_name,
                                   source_reference, source_version, observed_at)
            VALUES (:c, :t, 'PAYPAGE-CUST', 'Private Name', 'test', 'v1', CURRENT_TIMESTAMP)
        """), {"c": customer, "t": TENANT_A})
        for key, order in orders.items():
            connection.execute(text("""
                INSERT INTO orders (id, tenant_id, customer_id, order_key, order_date, status,
                    total_amount_minor, amount_received_minor, source_reference, source_version,
                    observed_at)
                VALUES (:o, :t, :c, :k, DATE '2027-05-01', 'delivered', 300000, 100000,
                    'test', 'v1', CURRENT_TIMESTAMP)
            """), {"o": order, "t": TENANT_A, "c": customer, "k": key})
        connection.execute(text("""
            INSERT INTO order_items (id, tenant_id, order_id, line_no, variant_id, sku,
                product_name, variant_name, quantity, unit_price_minor, line_total_minor,
                source_reference, source_version)
            VALUES (gen_random_uuid(), :t, :o, 1, :v, 'A-SHIRT-M', 'Tenant A Shirt', 'Medium',
                2, 150000, 300000, 'test', 'v1')
        """), {"t": TENANT_A, "o": orders["PAYPAGE-ORD"], "v": VARIANT_A})

    operations = TenantAuthority(identity_id=str(IDENTITY_A), membership_id=str(MEMBERSHIP_A),
                                 tenant_id=str(TENANT_A), role=MerchantRole.OPERATIONS,
                                 permission_version=1)
    settings = DatabasePaymentSettingsStore(engine)
    with pytest.raises(Denied):  # where money goes is owner/admin only
        settings.save(operations, PaymentSettingsInput(bkash_number="01712345678"), "corr")
    settings.save(authority_a(), PaymentSettingsInput(bkash_number="+880 1712-345678", cod_enabled=True), "corr")
    assert settings.get(authority_a()).bkash_number == "01712345678"
    assert settings.get(authority_b()).bkash_number is None

    create = database_pay_link_creator(engine)
    with pytest.raises(Denied):
        create(operations, "PAYPAGE-ORD", "corr")
    with pytest.raises(PayRejected):
        create(authority_b(), "PAYPAGE-ORD", "corr")  # tenant B cannot see the order
    link = create(authority_a(), "paypage-ord", "corr")
    assert link.url.startswith("https://app.example/pay/") and link.outstanding_bdt == 2000
    token = link.url.rsplit("/", 1)[1]
    with tenant_transaction(engine, authority_a()) as connection:
        stored = connection.execute(text(
            "SELECT token_hash FROM invoice_links WHERE order_id = :o"), {"o": orders["PAYPAGE-ORD"]}).scalar_one()
    assert stored == token_hash(token) and token not in stored

    read, claim = database_public_pay(engine)
    invoice = read(token)
    assert (invoice.outstanding_bdt, invoice.bkash_number, invoice.nagad_number, invoice.cod_enabled) == (
        2000, "01712345678", None, True)
    assert [line.product for line in invoice.lines] == ["Tenant A Shirt Medium"]
    public_text = jsonlib.dumps(invoice.model_dump(mode="json"))
    assert "PAYPAGE-CUST" not in public_text and "Private Name" not in public_text
    assert read("A" * 22) is None and read("not-a-token") is None

    def report(method, trx="", last3=""):
        return claim(ClaimInput(token=token, method=method, trx_id=trx, sender_last3=last3)).status

    assert report("nagad", "AB12CD34EF", "678") == "method_off"
    assert report("bkash", "bad", "678") == "invalid"
    assert report("bkash", "ab12cd34ef", "678") == "received"
    assert report("bkash", "AB12CD34EF", "678") == "duplicate"
    assert report("cod") == "received"
    assert report("bkash", "ZZ99YY88XX", "111") == "received"
    assert report("bkash", "QQ11WW22EE", "222") == "limit"  # 3 reports per link

    claims = DatabaseClaimStore(engine)
    assert claims.list_pending(authority_b()) == []
    pending = {(c.method, c.trx_id): c for c in claims.list_pending(authority_a())
               if c.order_key == "PAYPAGE-ORD"}
    assert set(pending) == {("bkash", "AB12CD34EF"), ("cod", None), ("bkash", "ZZ99YY88XX")}
    with pytest.raises(PayRejected, match="Cash on delivery"):
        claims.payment_payload(authority_a(), pending[("cod", None)].id, date(2027, 5, 2))
    with pytest.raises(Denied):
        claims.payment_payload(operations, pending[("bkash", "AB12CD34EF")].id, date(2027, 5, 2))

    store = DatabaseProposalStore(engine)
    payload = claims.payment_payload(authority_a(), pending[("bkash", "AB12CD34EF")].id, date(2027, 5, 2))
    assert payload["amount_minor"] == 200000 and "AB12CD34EF" in payload["note"]
    proposal = store.propose(authority_a(), "invoice_payment", "record_payment", payload,
                             required=Permission.FINANCE_RECORD_PAYMENT)
    assert store.approve(authority_a(), proposal.id, "corr-pay").result["status"] == "paid in full"
    with tenant_transaction(engine, authority_a()) as connection:
        status = connection.execute(text("SELECT status, proposal_id FROM payment_claims WHERE id = :id"),
                                    {"id": pending[("bkash", "AB12CD34EF")].id}).one()
    assert (status.status, status.proposal_id) == ("recorded", proposal.id)
    with pytest.raises(PayRejected, match="already paid"):
        claims.payment_payload(authority_a(), pending[("bkash", "ZZ99YY88XX")].id, date(2027, 5, 2))
    claims.dismiss(authority_a(), pending[("cod", None)].id, "corr")
    with pytest.raises(PayRejected):
        claims.dismiss(authority_a(), pending[("cod", None)].id, "corr")
    assert read(token).outstanding_bdt == 0
    assert report("cod") == "paid"

    # A pay link in a reminder draft is made only when the draft is approved.
    draft = store.propose(authority_a(), "invoice_payment", "save_draft", {
        "kind": "message", "title": "Reminder PAYPAGE-ORD2",
        "body": "Assalamu alaikum! BDT 2,000 is due. Pay here: [pay link] . Thank you!",
        "pay_link_order_key": "PAYPAGE-ORD2"})
    result = store.approve(authority_a(), draft.id, "corr-draft").result
    with tenant_transaction(engine, authority_a()) as connection:
        body = connection.execute(text("SELECT body FROM drafts WHERE id = :id"),
                                  {"id": UUID(result["draft_id"])}).scalar_one()
    assert "https://app.example/pay/" in body and "[pay link]" not in body

    # Expired links stop working; the app cannot forge claims or change links.
    with engine.begin() as connection:
        connection.execute(text("UPDATE invoice_links SET created_at = CURRENT_TIMESTAMP - INTERVAL '31 days', "
                                "expires_at = CURRENT_TIMESTAMP - INTERVAL '1 day' "
                                "WHERE token_hash = :h"), {"h": token_hash(token)})
    assert read(token) is None
    for statement in (
        "INSERT INTO payment_claims (id, tenant_id, link_id, order_id, method, amount_minor) "
        "SELECT gen_random_uuid(), tenant_id, id, order_id, 'cod', 1 FROM invoice_links LIMIT 1",
        "UPDATE payment_claims SET amount_minor = 1",
        "UPDATE invoice_links SET token_hash = repeat('0', 64)",
        "DELETE FROM payment_claims",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(engine, authority_a()) as connection:
                connection.execute(text(statement))


def test_signup_invites_and_member_changes_are_safe_and_isolated(migrated_database, monkeypatch):
    from backend.app.authorization import AuthorizationDenied as Denied
    from backend.app.inventory import database_inventory_reader as inventory_reader
    from backend.app.workspaces import (
        DatabaseMemberStore,
        InviteInput,
        WorkspaceDirectory,
        WorkspaceName,
        WorkspaceRejected,
    )

    monkeypatch.setenv("BIZPILOT_PUBLIC_APP_URL", "https://app.example")
    engine = migrated_database
    now = datetime.now(timezone.utc)
    founder = VerifiedIdentity("https://identity.example", "signup-founder", now, now)
    staff = VerifiedIdentity("https://identity.example", "signup-staff", now, now)
    directory = WorkspaceDirectory(engine)
    resolve = persistent_authority_resolver(engine)

    # Signup: one workspace per login, replay-safe, starts empty with one location.
    assert directory.list(founder) == []
    assert directory.create(founder, "founder@shop.example", WorkspaceName(name="Shop"))[0] == "created"
    outcome, tenant = directory.create(founder, "founder@shop.example", WorkspaceName(name="Second"))
    assert outcome == "exists"
    assert [(w.workspace_id, w.workspace_name, w.role.value) for w in directory.list(founder)] == [
        (tenant, "Shop", "owner")]
    assert directory.create(founder, "not an email", WorkspaceName(name="Shop"))[0] == "invalid"
    owner = resolve(founder, str(tenant))
    assert owner.role is MerchantRole.OWNER
    with pytest.raises(Denied):
        resolve(founder, str(TENANT_A))
    assert inventory_reader(engine)(owner, limit=10, after=None, low_stock_only=False).items == []
    with tenant_transaction(engine, owner) as connection:
        assert connection.execute(text("SELECT code FROM locations")).scalars().all() == ["MAIN"]

    # Invites: an owner invites, the invited email accepts once; other emails cannot.
    members = DatabaseMemberStore(engine)
    created = members.invite(owner, InviteInput(email="Staff@Shop.Example", role="viewer"), "corr")
    token = created.invite_url.rsplit("/", 1)[1]
    assert created.invite_url.startswith("https://app.example/join/")
    with tenant_transaction(engine, owner) as connection:
        stored = connection.execute(text("SELECT token_hash FROM workspace_invitations")).scalar_one()
    assert token not in stored
    with pytest.raises(WorkspaceRejected):
        members.invite(owner, InviteInput(email="founder@shop.example", role="admin"), "corr")
    assert directory.accept(staff, "someone@else.example", token).outcome == "wrong_email"
    joined = directory.accept(staff, "staff@shop.example", token)
    assert (joined.outcome, joined.workspace_id, joined.workspace_name) == ("accepted", tenant, "Shop")
    assert directory.accept(staff, "staff@shop.example", token).outcome == "used"
    assert directory.accept(staff, "staff@shop.example", "B" * 22).outcome == "not_found"
    viewer = resolve(staff, str(tenant))
    assert viewer.role is MerchantRole.VIEWER
    with pytest.raises(Denied):
        resolve(staff, str(TENANT_A))
    with pytest.raises(Denied):
        members.view(viewer)  # viewers cannot list members
    view = members.view(owner)
    assert [(m.email, m.role.value, m.is_you) for m in view.members] == [
        ("founder@shop.example", "owner", True), ("staff@shop.example", "viewer", False)]
    assert members.view(authority_a()).members[0].email is None  # tenant A sees only its own

    # Expired invitations stop working.
    late = members.invite(owner, InviteInput(email="late@shop.example", role="viewer"), "corr")
    with engine.begin() as connection:
        connection.execute(text("UPDATE workspace_invitations SET created_at = CURRENT_TIMESTAMP - INTERVAL '8 days', "
                                "expires_at = CURRENT_TIMESTAMP - INTERVAL '1 day' WHERE email = 'late@shop.example'"))
    late_staff = VerifiedIdentity("https://identity.example", "signup-late", now, now)
    assert directory.accept(late_staff, "late@shop.example", late.invite_url.rsplit("/", 1)[1]).outcome == "expired"

    # Role changes take effect on the next request; old authority stops working at once.
    staff_id = next(m.membership_id for m in view.members if not m.is_you)
    with pytest.raises(WorkspaceRejected, match="your own"):
        members.change_role(owner, UUID(owner.membership_id), MerchantRole.VIEWER, "corr")
    members.change_role(owner, staff_id, MerchantRole.OPERATIONS, "corr")
    with tenant_transaction(engine, viewer) as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM locations")).scalar_one() == 0
    operations = resolve(staff, str(tenant))
    assert (operations.role, operations.permission_version) == (MerchantRole.OPERATIONS, 2)

    # Linking an employee record to a login, then revoking the member.
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO employees (id, tenant_id, employee_key, name, role_title, joined_on)
            VALUES (gen_random_uuid(), :t, 'EMP-901', 'Signup Staff', 'Sales', DATE '2026-01-01')
        """), {"t": tenant})
    members.link_employee(owner, "EMP-901", staff_id, "corr")
    assert next(m for m in members.view(owner).members if m.membership_id == staff_id).employee_key == "EMP-901"
    with pytest.raises(WorkspaceRejected):
        members.link_employee(owner, "EMP-901", MEMBERSHIP_A, "corr")  # not a member here
    members.revoke_member(owner, staff_id, "corr")
    with pytest.raises(Denied):
        resolve(staff, str(tenant))
    assert directory.list(staff) == []

    # The runtime role cannot forge memberships, move them, or read signups.
    for statement in (
        "INSERT INTO memberships (id, tenant_id, identity_id, role) "
        "SELECT gen_random_uuid(), tenant_id, identity_id, 'owner' FROM memberships LIMIT 1",
        "UPDATE memberships SET identity_id = identity_id",
        "UPDATE memberships SET tenant_id = tenant_id",
        "UPDATE workspace_invitations SET role = 'owner'",
        "SELECT * FROM workspace_signups",
        "DELETE FROM memberships",
    ):
        with pytest.raises(DBAPIError):
            with tenant_transaction(engine, owner) as connection:
                connection.execute(text(statement))


def test_leads_are_scored_versioned_and_tenant_isolated(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected
    from backend.app.business_facts import database_customer_timeline_reader
    from backend.app.leads import DatabaseLeadStore, LeadInput, LeadRejected

    today = datetime.now(timezone.utc).date()
    leads, proposals = DatabaseLeadStore(migrated_database), DatabaseProposalStore(migrated_database)
    with migrated_database.begin() as connection:
        customer = connection.execute(text("""
            INSERT INTO customers (id, tenant_id, customer_key, display_name, source_reference, source_version,
                observed_at)
            VALUES (gen_random_uuid(), :t, 'CUST-LEAD', 'Repeat Buyer', 'test', 'v1', CURRENT_TIMESTAMP)
            RETURNING id"""), {"t": TENANT_A}).scalar_one()
        connection.execute(text("""
            INSERT INTO orders (id, tenant_id, customer_id, order_key, order_date, status, total_amount_minor,
                amount_received_minor, source_reference, source_version, observed_at)
            SELECT gen_random_uuid(), :t, :c, 'ORD-LEAD-' || n, CURRENT_DATE, 'delivered', 100000, 0, 'test',
                'v1', CURRENT_TIMESTAMP FROM generate_series(1, 60) AS n"""), {"t": TENANT_A, "c": customer})
    key = leads.create(authority_a(), LeadInput(
        name="Repeat Buyer", phone="+880 1712-345678", source="phone", interest="Tenant A shirt in blue",
        expected_value_bdt=5_000_000, customer_key="cust-lead"), "test")
    leads.create(authority_b(), LeadInput(name="Other Shop Lead", phone="01712345678"), "test")
    with pytest.raises(LeadRejected, match="already open"):
        leads.create(authority_a(), LeadInput(name="Same Phone", phone="01712345678"), "test")

    def applied(lead):
        return {r.rule for r in lead.reasons if r.applied}

    lead = leads.detail(authority_a(), key, today).lead
    assert applied(lead) == {"repeat_customer", "interest_in_stock", "high_value"}
    assert (lead.score, lead.band, lead.phone) == (50, "warm", "01712345678")
    viewer = replace(authority_a(), role=MerchantRole.VIEWER)
    seen = leads.detail(viewer, key, today)
    assert seen.lead.phone is None and seen.lead.phone_last4 == "5678"
    # A viewer's history has no orders or amounts.
    assert {e.channel for e in seen.timeline.events} == {"lead"}

    # A contact is logged by staff and moves the score; a viewer cannot log or approve.
    operations = replace(authority_a(), role=MerchantRole.OPERATIONS)
    assert leads.log_contact(operations, key, "call", "Asked about sizes")
    assert leads.detail(operations, key, today).lead.band == "hot"
    for role in (MerchantRole.VIEWER, MerchantRole.FINANCE_VIEWER):
        with pytest.raises(AuthorizationDenied):
            leads.log_contact(replace(authority_a(), role=role), key, "call", "no")
    payload = {"lead_key": key, "record_version": 1, "status": "qualified",
               "next_follow_up_on": (today + timedelta(days=2)).isoformat()}
    first = proposals.propose(operations, "lead_manager", "update_lead", payload)
    stale = proposals.propose(authority_a(), "lead_manager", "update_lead", {**payload, "status": "contacted"})
    for role in (MerchantRole.VIEWER, MerchantRole.OPERATIONS, MerchantRole.GROWTH):
        with pytest.raises(AuthorizationDenied):
            proposals.approve(replace(authority_a(), role=role), first.id, "test")
    with pytest.raises(ProposalRejected, match="not found"):
        proposals.approve(authority_b(), first.id, "test")
    assert proposals.approve(authority_a(), first.id, "test").result["status"] == "qualified"
    with pytest.raises(ProposalRejected, match="changed since"):
        proposals.approve(authority_a(), stale.id, "test")
    proposals.reject(authority_a(), stale.id, "test")

    # The history pages through every row once, newest first, and matches the agent's view.
    collected, cursor = [], None
    while True:
        page = leads.customer_timeline(authority_a(), "CUST-LEAD", cursor)[1]
        collected += page.events
        cursor = page.next_cursor
        if cursor is None:
            break
    assert len({(e.kind, e.summary) for e in collected}) == len(collected) == 60 + 3  # orders + lead events
    assert [e.at for e in collected] == sorted((e.at for e in collected), reverse=True)
    assert database_customer_timeline_reader(migrated_database)(authority_a(), "CUST-LEAD").order_count == 50
    with pytest.raises(ValueError):
        leads.customer_timeline(authority_a(), "CUST-LEAD", "not-a-cursor")

    # Import is one transaction; a phone with an open lead is skipped and reported.
    result = leads.import_rows(authority_a(), [LeadInput(name="New One", phone="01812345678", source="import"),
                                               LeadInput(name="Repeat", phone="01712345678", source="import")], "test")
    assert (result.created, result.skipped) == (1, 1) and "Row 3" in result.errors[0]

    assert leads.detail(authority_b(), key, today) is None
    assert [x.name for x in leads.list(authority_b(), today).leads] == ["Other Shop Lead"]
    with tenant_transaction(migrated_database, authority_b()) as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM leads WHERE tenant_id = :a"), {"a": TENANT_A}).scalar_one() == 0
        assert connection.execute(text("SELECT COUNT(*) FROM lead_events WHERE tenant_id = :a"),
                                  {"a": TENANT_A}).scalar_one() == 0
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_b()) as connection:
            connection.execute(text("INSERT INTO leads (id, tenant_id, lead_key, display_name, source) "
                                    "VALUES (gen_random_uuid(), :a, 'LD-X', 'Forged', 'phone')"), {"a": TENANT_A})
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(text("UPDATE leads SET phone = NULL, phone_last4 = NULL"))


def test_chat_widget_is_capped_idempotent_and_tenant_isolated(migrated_database, monkeypatch):
    import json

    from backend.app.leads import DatabaseLeadStore, LeadInput
    from backend.app.widget import (
        DatabaseWidgetChat,
        DatabaseWidgetSettings,
        WidgetRejected,
        WidgetSettingsInput,
        session_hash,
    )

    monkeypatch.setenv("BIZPILOT_TURNSTILE_SECRET", "x")
    settings, chat = DatabaseWidgetSettings(migrated_database), DatabaseWidgetChat(migrated_database)
    shop = WidgetSettingsInput(enabled=True, allowed_origins=["https://shop-a.example"], daily_message_cap=3)
    with pytest.raises(AuthorizationDenied):
        settings.save(replace(authority_a(), role=MerchantRole.OPERATIONS), shop, "test")
    saved = settings.save(authority_a(), shop, "test")
    with pytest.raises(WidgetRejected, match="Someone else"):
        settings.save(authority_a(), shop, "test")  # still says "nothing saved yet"
    other = settings.save(authority_b(), shop.model_copy(update={"allowed_origins": ["https://shop-b.example"]}), "test")
    assert saved.public_key != other.public_key and saved.record_version == 1

    # Only the shop's own origin can start a chat, and switching off ends every chat.
    assert chat.start(saved.public_key, "https://shop-b.example") == ("origin", "")
    assert chat.start("A" * 22, "https://shop-a.example")[0] == "not_found"
    status, token = chat.start(saved.public_key, "https://shop-a.example")
    a = session_hash(token)
    b = session_hash(chat.start(other.public_key, "https://shop-b.example")[1])
    assert status == "started" and token not in json.dumps(chat.config(saved.public_key).model_dump())

    # Each chat sees its own shop's catalog, with no count, cost or SKU.
    ours, theirs = chat.catalog(a, ["tenant"]), chat.catalog(b, ["tenant"])
    assert {r["product"] for r in ours} == {"Tenant A Shirt"} and {r["product"] for r in theirs} == {"Tenant B Shoe"}
    assert set(ours[0]) == {"product", "variant", "price_minor", "in_stock"}
    assert ours[0]["in_stock"] is True and chat.catalog(a, ["shoe"]) == []

    first = chat.receive(a, "hello")
    assert (first["status"], first["position"], first["history"]) == ("ok", 1, [])
    assert set(first["shop"]) == {"shop_name", "tagline", "delivery_info", "payment_methods", "return_policy",
                                  "contact_info"}
    assert chat.reply(a, "Hi!") == 2
    assert [h["role"] for h in chat.receive(a, "again")["history"]] == ["customer", "agent"]
    assert [m.body for m in chat.messages(a, 1).messages] == ["Hi!", "again"] and chat.messages(b, 0).messages == []
    assert chat.messages(session_hash("unknown"), 0) is None

    # The daily cap is per shop, across sessions.
    a2 = session_hash(chat.start(saved.public_key, "https://shop-a.example")[1])
    assert chat.receive(a2, "third")["status"] == "ok"
    assert chat.receive(a, "fourth")["status"] == "daily_limit" and chat.receive(b, "hi")["status"] == "ok"
    assert settings.get(authority_a()).messages_today == 3
    with migrated_database.begin() as connection:
        connection.execute(text("UPDATE widget_sessions SET message_count = 30 WHERE session_token_hash = :h"), {"h": b})
    assert chat.receive(b, "hi")["status"] == "session_limit"

    # One lead per session; a known phone is linked, not duplicated; a missing phone is filled in later.
    leads, today = DatabaseLeadStore(migrated_database), datetime.now(timezone.utc).date()

    def widget_leads(authority):
        return [x for x in leads.list(authority, today).leads if x.source == "widget"]

    assert chat.capture_lead(a, LeadInput(name="Web Visitor", source="widget", interest="black shirt")) == "saved"
    assert chat.capture_lead(a, LeadInput(name="Web Visitor", phone="01912345678", source="widget")) == "saved"
    assert [(x.name, x.phone) for x in widget_leads(authority_a())] == [("Web Visitor", "01912345678")]
    assert chat.capture_lead(a2, LeadInput(name="Same Person", phone="01912345678", source="widget")) == "saved"
    assert len(widget_leads(authority_a())) == 1 and widget_leads(authority_b()) == []
    assert chat.reply(a, "A person will reply.", "discount") and chat.reply(a, "x", "discount") is None
    timeline = leads.detail(authority_a(), widget_leads(authority_a())[0].lead_key, today).timeline.events
    assert sum("Asked for a person" in e.summary for e in timeline) == 1

    # An expired chat and a switched-off widget both stop at once.
    with migrated_database.begin() as connection:
        connection.execute(text("UPDATE widget_sessions SET expires_at = CURRENT_TIMESTAMP WHERE session_token_hash = :h"),
                           {"h": a2})
    assert chat.receive(a2, "hi")["status"] == "expired" and chat.reply(a2, "x") is None
    assert chat.capture_lead(a2, LeadInput(name="Late", source="widget")) == "expired"
    settings.save(authority_a(), shop.model_copy(update={"enabled": False, "record_version": 1}), "test")
    assert chat.config(saved.public_key) is None and chat.receive(a, "hi")["status"] == "expired"

    # Members cannot read sessions or forge messages, and never see the other shop's.
    with tenant_transaction(migrated_database, authority_b()) as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM widget_messages WHERE tenant_id = :a"),
                                  {"a": TENANT_A}).scalar_one() == 0
    for statement in ("SELECT * FROM widget_sessions", "SELECT bizpilot_widget_config('x')",
                      "INSERT INTO widget_messages SELECT * FROM widget_messages"):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))


def test_a_handoff_silences_the_ai_until_a_person_resolves_it(migrated_database, monkeypatch):
    from backend.app.inbox import DatabaseInbox, InboxRejected
    from backend.app.leads import DatabaseLeadStore, LeadInput
    from backend.app.widget import DatabaseWidgetChat, DatabaseWidgetSettings, WidgetSettingsInput, session_hash

    monkeypatch.setenv("BIZPILOT_TURNSTILE_SECRET", "x")
    settings, chat = DatabaseWidgetSettings(migrated_database), DatabaseWidgetChat(migrated_database)
    inbox, today = DatabaseInbox(migrated_database), datetime.now(timezone.utc).date()

    def open_shop(authority, origin):
        now = settings.get(authority)
        saved = settings.save(authority, WidgetSettingsInput(enabled=True, allowed_origins=[origin], daily_message_cap=300,
                                                             record_version=now.record_version), "test")
        return session_hash(chat.start(saved.public_key, origin)[1])

    a, b = open_shop(authority_a(), "https://shop-a.example"), open_shop(authority_b(), "https://shop-b.example")
    before = {t.ticket_key for t in inbox.view(authority_a()).tickets}
    # A lead of the visitor's own, so the inbox can show who it is.
    assert chat.capture_lead(a, LeadInput(name="Chat Visitor", phone="01655555501", source="widget")) == "saved"
    assert chat.receive(a, "any discount?")["status"] == "ok"
    # The answer that hands over is stored with its ticket. A second one, still being written by the
    # model at that moment, is not stored and opens no second ticket.
    assert chat.reply(a, "A person will reply.", "discount") == 2
    assert chat.reply(a, "It costs 850 taka", "complaint") is None and chat.reply(a, "Hello") is None
    ticket, = [t for t in inbox.view(authority_a()).tickets if t.ticket_key not in before]
    assert (ticket.reason, ticket.status, ticket.needs_reply, ticket.customer_name) == ("discount", "open", True, "Chat Visitor")
    key = ticket.ticket_key

    # While it is open the message is stored and nothing is given to a model.
    waiting = chat.receive(a, "are you there?")
    assert waiting["status"] == "waiting" and "history" not in waiting
    assert chat.messages(a, 0).waiting is True

    # The other shop cannot see or answer it, and a viewer cannot open the inbox at all.
    assert inbox.detail(authority_b(), key, today) is None and key not in {t.ticket_key for t in inbox.view(authority_b()).tickets}
    for forbidden in (lambda: inbox.reply(authority_b(), key, "x"), lambda: inbox.resolve(authority_b(), key, "test")):
        with pytest.raises(LookupError):
            forbidden()
    viewer = replace(authority_a(), role=MerchantRole.VIEWER)
    for denied in (lambda: inbox.view(viewer), lambda: inbox.reply(viewer, key, "x")):
        with pytest.raises(AuthorizationDenied):
            denied()

    inbox.reply(authority_a(), key, "Yes, how can I help?")
    detail = inbox.detail(authority_a(), key, today)
    assert [m.role for m in detail.messages] == ["customer", "agent", "customer", "owner"]
    assert chat.reply(a, "Too late") is None
    assert (detail.ticket.status, detail.ticket.assigned_to_you, detail.ticket.needs_reply) == ("assigned", True, False)
    assert detail.ticket.first_reply_at is not None and inbox.view(authority_a()).median_first_reply_minutes == 0
    assert {"Asked for a person in the website chat: discount", f"Replied in the website chat ({key})"} <= {
        e.summary for e in detail.timeline.events}
    assert DatabaseLeadStore(migrated_database).detail(authority_a(), detail.lead.lead_key, today).lead.last_contact_on is not None
    assert [m.role for m in chat.messages(a, 3).messages] == ["owner"]
    assert chat.receive(a, "thanks")["status"] == "waiting"
    assert inbox.detail(authority_a(), key, today).ticket.needs_reply is True

    # Resolved: the AI is back with the whole conversation, and a later request opens a new ticket.
    inbox.assign_to_me(authority_a(), key, "test")
    inbox.resolve(authority_a(), key, "test")
    with pytest.raises(InboxRejected, match="already resolved"):
        inbox.reply(authority_a(), key, "late")
    back = chat.receive(a, "price koto?")
    assert back["status"] == "ok" and [h["role"] for h in back["history"]] == [
        "customer", "agent", "customer", "owner", "customer"]
    assert chat.reply(a, "Of course.", "human_requested")
    assert len({t.ticket_key for t in inbox.view(authority_a()).tickets} - before) == 2

    # An ended chat takes no reply; members cannot open tickets, read token hashes or speak as someone else.
    newest = next(t.ticket_key for t in inbox.view(authority_a()).tickets if t.status == "open")
    with migrated_database.begin() as connection:
        connection.execute(text("UPDATE widget_sessions SET expires_at = CURRENT_TIMESTAMP WHERE session_token_hash = :h"), {"h": a})
    with pytest.raises(InboxRejected, match="has ended"):
        inbox.reply(authority_a(), newest, "hello?")
    assert chat.receive(b, "bad service")["status"] == "ok" and chat.reply(b, "Sorry.", "complaint")
    forge = ("INSERT INTO widget_messages (tenant_id, session_id, position, role, body, membership_id) "
             "SELECT tenant_id, id, 99, {role}, 'forged', {member} FROM widget_sessions LIMIT 1")
    member = "NULLIF(current_setting('app.membership_id', true), '')::uuid"
    for statement in ("SELECT session_token_hash FROM widget_sessions",
                      "INSERT INTO handoff_tickets (id, tenant_id, ticket_key, session_id, reason) "
                      "SELECT gen_random_uuid(), tenant_id, 'HT-00000000', id, 'discount' FROM widget_sessions LIMIT 1",
                      forge.format(role="'agent'", member=member), forge.format(role="'customer'", member=member),
                      forge.format(role="'owner'", member="NULL")):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))


def test_follow_ups_are_drafted_once_a_day_and_put_off_for_three(migrated_database):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected
    from backend.app.business_date import DEMO_REFERENCE_DATE
    from backend.app.leads import DatabaseLeadStore, LeadInput
    from backend.app.next_actions import DatabaseNextActions, follow_up_payload
    from backend.app.quotations import shop_today

    leads, actions = DatabaseLeadStore(migrated_database), DatabaseNextActions(migrated_database)
    proposals, today = DatabaseProposalStore(migrated_database), shop_today()
    key = leads.create(authority_a(), LeadInput(name="Follow Me", phone="01655555502", interest="shirt"), "test")

    def plan(day):
        with migrated_database.begin() as connection:
            connection.execute(text("UPDATE leads SET next_follow_up_on = :d WHERE lead_key = :k"), {"d": day, "k": key})

    def mine(authority=None):
        # Staging pins the business date to 1 November; a lead's own dates must not depend on it.
        return actions.find(authority or authority_a(), key, DEMO_REFERENCE_DATE)

    assert mine() is None
    plan(today)
    assert (mine().rule, mine().name, mine().drafted_today) == ("follow_up_due", "Follow Me", False)
    assert mine(authority_b()) is None

    # One waiting draft per person per day, whoever asks and whatever it says.
    first = proposals.propose(authority_a(), "follow_up", "save_draft", follow_up_payload(key, "Follow Me", "Hello, are you free?"))
    again = proposals.propose(authority_a(), "workflow", "save_draft", follow_up_payload(key, "Follow Me", "Another text here"))
    assert again.id == first.id and mine().drafted_today
    proposals.reject(authority_a(), first.id, "test")
    assert not mine().drafted_today
    second = proposals.propose(authority_a(), "follow_up", "save_draft", follow_up_payload(key, "Follow Me", "Hello, are you free?"))
    assert second.id != first.id
    draft_id = proposals.approve(authority_a(), second.id, "test").result["draft_id"]
    with pytest.raises(ProposalRejected, match="already drafted today"):
        proposals.propose(authority_a(), "follow_up", "save_draft", follow_up_payload(key, "Follow Me", "One more, please"))
    assert "Message drafted: Follow-up: Follow Me" in {
        e.summary for e in leads.detail(authority_a(), key, today).timeline.events}
    # The same key in another shop is another person, and never links to this shop's lead.
    other = proposals.propose(authority_b(), "follow_up", "save_draft", follow_up_payload(key, "X", "Hello from shop B"))
    proposals.approve(authority_b(), other.id, "test")
    with migrated_database.begin() as connection:
        linked = connection.execute(text("SELECT tenant_id, lead_id IS NOT NULL AS linked FROM drafts WHERE kind = 'follow_up'"))
        assert {(row.tenant_id, row.linked) for row in linked} == {(TENANT_A, True), (TENANT_B, False)}
    assert draft_id

    # A lead and the customer it belongs to are one person: one entry on the list and one draft a day.
    with migrated_database.begin() as connection:
        connection.execute(text("""
            INSERT INTO customers (id, tenant_id, customer_key, display_name, source_reference, source_version, observed_at)
            VALUES (gen_random_uuid(), :t, 'CUST-A', 'Same Human', 'test', '1', CURRENT_TIMESTAMP)"""), {"t": TENANT_A})
    twin = leads.create(authority_a(), LeadInput(name="Same Human", customer_key="CUST-A"), "test")
    with migrated_database.begin() as connection:
        connection.execute(text("UPDATE leads SET next_follow_up_on = :d WHERE lead_key = :k"), {"d": today, "k": twin})
        connection.execute(text("""
            INSERT INTO quotations (id, tenant_id, quote_key, proposal_id, customer_id, customer_name, status, sent_at,
                valid_until, subtotal_minor, total_minor, approved_by_membership_id)
            SELECT gen_random_uuid(), :t, 'Q-2020-0001', gen_random_uuid(), id, 'Same Human', 'sent',
                CURRENT_TIMESTAMP - INTERVAL '5 days', :d, 100, 100, :m FROM customers
            WHERE tenant_id = :t AND customer_key = 'CUST-A'"""), {"t": TENANT_A, "d": today + timedelta(days=9), "m": MEMBERSHIP_A})

    def listed():
        return [(a.subject_key, a.drafted_today) for a in actions.list(authority_a(), today).actions
                if a.subject_key in (twin, "CUST-A")]

    def ask(subject, store=proposals):
        return store.propose(authority_a(), "workflow", "save_draft", follow_up_payload(subject, "Same Human", f"Hello, {subject}!"))

    assert listed() == [("CUST-A", False)]
    with ThreadPoolExecutor(2) as pool:
        by_lead, by_customer = pool.map(ask, (twin, "CUST-A"))
    assert by_lead.id == by_customer.id and listed() == [("CUST-A", True)]
    # One nobody decided in time gives its place to a new one, which the index would otherwise refuse.
    later = DatabaseProposalStore(migrated_database, clock=lambda: datetime.now(timezone.utc) + timedelta(hours=2))
    fresh = ask(twin, later)
    assert fresh.id != by_lead.id and later.approve(authority_a(), fresh.id, "test").status == "succeeded"
    with pytest.raises(ProposalRejected, match="already drafted today"):
        ask("CUST-A", later)
    with pytest.raises(DBAPIError, match="uq_proposals_follow_up"):
        with migrated_database.begin() as connection:
            connection.execute(text("UPDATE action_proposals SET status = 'pending' WHERE id = :i"), {"i": by_lead.id})
    with migrated_database.begin() as connection:
        connection.execute(text("DELETE FROM quotations WHERE quote_key = 'Q-2020-0001'"))

    # "Not today" lasts three days.
    viewer = replace(authority_a(), role=MerchantRole.VIEWER)
    with pytest.raises(AuthorizationDenied):
        actions.dismiss(viewer, mine(), "", "test")
    assert actions.dismiss(authority_a(), mine(), "busy", "test") == today + timedelta(days=3)
    assert mine() is None
    with tenant_transaction(migrated_database, authority_b()) as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM follow_up_dismissals")).scalar_one() == 0
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_b()) as connection:
            connection.execute(text("INSERT INTO follow_up_dismissals (tenant_id, subject_key, priority, dismissed_until, "
                                    "membership_id) VALUES (:t, 'LD-X', 1, CURRENT_DATE, :m)"),
                               {"t": TENANT_A, "m": MEMBERSHIP_A})
    with migrated_database.begin() as connection:
        connection.execute(text("UPDATE follow_up_dismissals SET dismissed_until = :d"), {"d": today})
    assert mine() is not None

    # Marking the person as contacted settles today's follow-up.
    assert leads.log_contact(authority_a(), key, "message", "Contacted from the follow-up list")
    assert mine() is None


def test_quotations_price_accept_and_convert_once(migrated_database, monkeypatch):
    from backend.app.actions import DatabaseProposalStore, ProposalRejected
    from backend.app.leads import DatabaseLeadStore, LeadInput
    from backend.app.quotations import (
        DatabaseQuotationStore,
        QuotationRejected,
        QuoteRequest,
        QuoteRequestLine,
        database_public_quotations,
        with_discount,
    )

    monkeypatch.setenv("BIZPILOT_PUBLIC_APP_URL", "https://app.example")
    today = datetime.now(timezone.utc).date()
    store, leads = DatabaseQuotationStore(migrated_database), DatabaseLeadStore(migrated_database)
    proposals = DatabaseProposalStore(migrated_database)
    read, accept = database_public_quotations(migrated_database)
    item = next(i for i in store.catalog(authority_a()) if "Tenant A" in i.product)
    lead = leads.create(authority_a(), LeadInput(name="Quote Buyer", phone="01512345678"), "test")
    request = QuoteRequest(lead_key=lead.lower(), lines=[QuoteRequestLine(sku=item.sku.lower(), quantity=3)])
    staff = replace(authority_a(), role=MerchantRole.OPERATIONS)
    payload = store.prepare(staff, request)
    assert payload["lead_key"] == lead and payload["total_minor"] == 3 * item.price_minor
    for bad in (request.model_copy(update={"lead_key": "LD-NOPE"}), request.model_copy(update={"lead_key": None}),
                request.model_copy(update={"lines": [QuoteRequestLine(sku="NOPE", quantity=1)]})):
        with pytest.raises(QuotationRejected):
            store.prepare(staff, bad)
    with pytest.raises(QuotationRejected):  # another shop's lead and product
        store.prepare(authority_b(), request)

    # Only a member who may approve quotations can put a discount in one.
    discounted = with_discount(payload, 5000)
    with pytest.raises(ProposalRejected, match="Only an owner"):
        proposals.propose(staff, "quotation", "draft_quotation", discounted)
    asked = proposals.propose(staff, "quotation", "draft_quotation", payload)
    with pytest.raises(AuthorizationDenied):
        proposals.approve(staff, asked.id, "test")
    with pytest.raises(AuthorizationDenied):
        store.pending_payload(staff, asked.id)
    assert store.pending_payload(authority_a(), asked.id) == payload

    # A discount swaps the waiting quotation for a new one in a single step. Whoever comes second, with
    # an approval or another discount, finds nothing waiting, so one request makes one quotation.
    def swap(who, proposal_id, wanted):
        return proposals.replace(who, proposal_id, wanted, Permission.QUOTES_APPROVE, "test")

    noted = proposals.propose(staff, "quotation", "draft_quotation", {**payload, "note": "Swap me"})
    with pytest.raises(AuthorizationDenied):
        swap(staff, noted.id, with_discount(noted.payload, 100))
    with pytest.raises(ProposalRejected, match="not found"):
        swap(authority_b(), noted.id, with_discount(noted.payload, 100))
    assert swap(authority_a(), noted.id, noted.payload).id == noted.id  # nothing changed, nothing replaced
    with ThreadPoolExecutor(2) as pool:
        raced = [pool.submit(swap, authority_a(), noted.id, with_discount(noted.payload, 100)),
                 pool.submit(proposals.approve, authority_a(), noted.id, "test")]
        failed = [r.exception() for r in raced if r.exception()]
    assert len(failed) == 1 and isinstance(failed[0], ProposalRejected)
    with pytest.raises(ProposalRejected, match="no longer waiting"):
        swap(authority_a(), noted.id, with_discount(noted.payload, 200))
    waiting = [p for p in proposals.list_pending(authority_a()) if p.payload.get("note") == "Swap me"]
    made = store.list(authority_a())
    assert len(waiting) + len(made) == 1
    for left in waiting:
        proposals.reject(authority_a(), left.id, "test")
    with migrated_database.begin() as connection:  # the numbers below start from the first quotation
        connection.execute(text("DELETE FROM quotations"))

    def reprice(minor):
        with migrated_database.begin() as connection:
            connection.execute(text("UPDATE product_variants SET base_price_minor = :p WHERE tenant_id = :t AND sku = :s"),
                               {"p": minor, "t": TENANT_A, "s": item.sku})

    reprice(item.price_minor + 100)
    with pytest.raises(ProposalRejected, match="price changed"):
        proposals.approve(authority_a(), asked.id, "test")
    assert store.list(authority_a()) == []
    reprice(item.price_minor)

    owned = proposals.propose(authority_a(), "quotation", "draft_quotation", discounted,
                              required=Permission.QUOTES_APPROVE)
    key = proposals.approve(authority_a(), owned.id, "test").result["quote_key"]
    second = proposals.approve(authority_a(), asked.id, "test").result["quote_key"]
    assert key.endswith("-0001") and second.endswith("-0002")
    quote = store.get(authority_a(), key)
    assert (quote.status, quote.total_minor, quote.phone_last4) == ("approved", 3 * item.price_minor - 5000, "5678")
    assert leads.detail(authority_a(), lead, today).lead.status == "quoted"

    # Sharing marks it sent and moves the score. The link shows no customer data, and accepting is idempotent.
    with pytest.raises(QuotationRejected, match="not been shared"):
        store.conversion_payload(authority_a(), key)
    with pytest.raises(AuthorizationDenied):
        store.share(staff, key, "test")
    link = store.share(authority_a(), key, "test")
    assert link.url.startswith("https://app.example/q/")
    assert "quote_sent" in {r.rule for r in leads.detail(authority_a(), lead, today).lead.reasons if r.applied}
    token = link.url.rsplit("/", 1)[1]
    # Sharing again stops the earlier link, for reading and for accepting. A member cannot bring it back
    # with a later expiry, and the other shop cannot revoke ours.
    wrong_person, token = token, store.share(authority_a(), key, "test").url.rsplit("/", 1)[1]
    assert read(wrong_person) is None and accept(wrong_person) == "not_found"
    with pytest.raises(DBAPIError):
        with tenant_transaction(migrated_database, authority_a()) as connection:
            connection.execute(text("UPDATE quotation_links SET expires_at = now()"))
    with tenant_transaction(migrated_database, authority_b()) as connection:
        assert connection.execute(text("UPDATE quotation_links SET revoked_at = now()")).rowcount == 0
    page = read(token)
    assert page.quote_key == key and "Quote Buyer" not in page.model_dump_json() and "5678" not in page.model_dump_json()
    assert read("A" * 22) is None and accept("A" * 22) == accept("not-a-token") == "not_found"
    assert accept(token) == accept(token) == "accepted"
    events = [e.summary for e in leads.detail(authority_a(), lead, today).timeline.events]
    assert sum("Accepted quotation" in e for e in events) == 1

    # Two people asking to convert still make one order, one customer and a won lead.
    conversion = store.conversion_payload(authority_a(), key)
    first = proposals.propose(authority_a(), "quotation", "convert_quotation", conversion)
    again = proposals.propose(authority_a(), "quotation", "convert_quotation", {**conversion, "customer_name": "x"})
    order_key = proposals.approve(authority_a(), first.id, "test").result["order_key"]
    with pytest.raises(ProposalRejected, match="already an order"):
        proposals.approve(authority_a(), again.id, "test")
    with migrated_database.connect() as connection:
        order = connection.execute(text("""
            SELECT o.total_amount_minor, o.status, o.source_version, SUM(i.quantity) AS units, COUNT(*) AS lines
            FROM orders o JOIN order_items i ON i.tenant_id = o.tenant_id AND i.order_id = o.id
            WHERE o.tenant_id = :t AND o.order_key LIKE 'ORD-Q-%' GROUP BY o.id"""), {"t": TENANT_A}).mappings().one()
        assert connection.execute(text("SELECT SUM(quantity) FROM inventory_balances WHERE tenant_id = :t"),
                                  {"t": TENANT_A}).scalar_one() is not None
    assert (order["total_amount_minor"], order["status"], order["units"]) == (quote.total_minor, "confirmed", 3)
    assert order["source_version"].startswith("quote:")
    done = store.get(authority_a(), key)
    won = leads.detail(authority_a(), lead, today).lead
    assert (done.status, done.order_key) == ("converted", order_key)
    assert won.status == "won" and won.customer_key == done.customer_key

    # An expired quotation cannot be accepted or converted, and a cancelled one's link stops working.
    late = store.share(authority_a(), second, "test").url.rsplit("/", 1)[1]
    with migrated_database.begin() as connection:
        connection.execute(text("UPDATE quotations SET valid_until = CURRENT_DATE - 2 WHERE tenant_id = :t AND quote_key = :k"),
                           {"t": TENANT_A, "k": second})
    assert read(late).status == accept(late) == "expired" == store.get(authority_a(), second).status
    with pytest.raises(QuotationRejected, match="expired"):
        store.conversion_payload(authority_a(), second)
    forced = proposals.propose(authority_a(), "quotation", "convert_quotation", {"quote_key": second})
    with pytest.raises(ProposalRejected, match="expired"):
        proposals.approve(authority_a(), forced.id, "test")
    store.cancel(authority_a(), second, "test")
    assert read(late) is None and accept(late) == "not_found"
    with migrated_database.begin() as connection:
        connection.execute(text("UPDATE quotation_links SET expires_at = CURRENT_TIMESTAMP"))
    assert read(token) is None and accept(token) == "not_found"

    # The other shop sees and changes nothing; members cannot rewrite amounts or call the public functions.
    assert store.list(authority_b()) == [] and store.get(authority_b(), key) is None
    with pytest.raises(QuotationRejected, match="not found"):
        store.cancel(authority_b(), key, "test")
    with tenant_transaction(migrated_database, authority_b()) as connection:
        for table in ("quotations", "quotation_items", "quotation_links"):
            assert connection.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one() == 0
    for statement in ("UPDATE quotations SET discount_minor = 0", "UPDATE quotation_items SET quantity = 1",
                      "SELECT bizpilot_accept_quotation('x')", "DELETE FROM quotations",
                      f"INSERT INTO customers (id, tenant_id, customer_key, display_name, source_reference, "
                      f"source_version, observed_at) VALUES (gen_random_uuid(), '{TENANT_B}', 'X', 'X', 'x', 'x', now())"):
        with pytest.raises(DBAPIError):
            with tenant_transaction(migrated_database, authority_a()) as connection:
                connection.execute(text(statement))



def test_customer_accounts_see_only_their_grants_and_never_staff_data(migrated_database, monkeypatch):
    from backend.app.customers import (
        CustomerDirectory,
        CustomerInviteInput,
        CustomerRejected,
        DatabaseCustomerInvites,
    )
    from backend.app.pay_links import new_token, token_hash

    monkeypatch.setenv("BIZPILOT_PUBLIC_APP_URL", "https://app.example")
    engine = migrated_database
    now = datetime.now(timezone.utc)
    alice = VerifiedIdentity("https://identity.example", "customer-alice", now, now)
    mallory = VerifiedIdentity("https://identity.example", "customer-mallory", now, now)
    directory, invites = CustomerDirectory(engine), DatabaseCustomerInvites(engine)
    resolve = persistent_authority_resolver(engine)

    buyer, other = UUID("10000000-0000-0000-0000-0000000000d1"), UUID("10000000-0000-0000-0000-0000000000d2")
    buyer_b = UUID("20000000-0000-0000-0000-0000000000d3")
    orders = {"CUSTACC-A1": (TENANT_A, buyer), "CUSTACC-A2": (TENANT_A, buyer),
              "CUSTACC-A3": (TENANT_A, other), "CUSTACC-B1": (TENANT_B, buyer_b)}
    order_ids = {key: UUID(int=0xD100 + index) for index, key in enumerate(orders)}
    quote_id = UUID("10000000-0000-0000-0000-0000000000d9")
    tokens = {name: new_token() for name in ("pay", "pay_b", "pay_old", "quote")}
    with engine.begin() as connection:
        for customer, tenant, key in ((buyer, TENANT_A, "CUSTACC-BUYER"), (other, TENANT_A, "CUSTACC-OTHER"),
                                      (buyer_b, TENANT_B, "CUSTACC-BUYER-B")):
            connection.execute(text("""
                INSERT INTO customers (id, tenant_id, customer_key, display_name, source_reference,
                                       source_version, observed_at)
                VALUES (:c, :t, :k, 'Private Name', 'test', 'v1', CURRENT_TIMESTAMP)
            """), {"c": customer, "t": tenant, "k": key})
        for key, (tenant, customer) in orders.items():
            connection.execute(text("""
                INSERT INTO orders (id, tenant_id, customer_id, order_key, order_date, status,
                    total_amount_minor, amount_received_minor, source_reference, source_version, observed_at)
                VALUES (:o, :t, :c, :k, DATE '2027-06-01', 'delivered', 200000, 50000, 'test', 'v1',
                    CURRENT_TIMESTAMP)
            """), {"o": order_ids[key], "t": tenant, "c": customer, "k": key})
        connection.execute(text("""
            INSERT INTO quotations (id, tenant_id, quote_key, proposal_id, customer_id, customer_name,
                valid_until, subtotal_minor, total_minor, approved_by_membership_id)
            VALUES (:q, :t, 'QT-CUSTACC', gen_random_uuid(), :c, 'Private Name',
                CURRENT_DATE + 7, 90000, 90000, :m)
        """), {"q": quote_id, "t": TENANT_A, "c": buyer, "m": MEMBERSHIP_A})
        for name, tenant, order, member, expires in (
                ("pay", TENANT_A, "CUSTACC-A1", MEMBERSHIP_A, "1 day"),
                ("pay_b", TENANT_B, "CUSTACC-B1", MEMBERSHIP_B, "1 day"),
                ("pay_old", TENANT_A, "CUSTACC-A3", MEMBERSHIP_A, "-1 day")):
            connection.execute(text(f"""
                INSERT INTO invoice_links (id, tenant_id, order_id, token_hash, created_by_membership_id,
                    created_at, expires_at)
                VALUES (gen_random_uuid(), :t, :o, :h, :m, CURRENT_TIMESTAMP - INTERVAL '2 days',
                    CURRENT_TIMESTAMP + INTERVAL '{expires}')
            """), {"t": tenant, "o": order_ids[order], "h": token_hash(tokens[name]), "m": member})
        connection.execute(text("""
            INSERT INTO quotation_links (id, tenant_id, quotation_id, token_hash, created_by_membership_id,
                expires_at)
            VALUES (gen_random_uuid(), :t, :q, :h, :m, CURRENT_TIMESTAMP + INTERVAL '1 day')
        """), {"t": TENANT_A, "q": quote_id, "h": token_hash(tokens["quote"]), "m": MEMBERSHIP_A})

    # A new login sees nothing, and bad links reveal nothing.
    assert directory.shops(alice) == []
    assert directory.view(alice, TENANT_A) is None
    assert directory.link(alice, "alice@example.com", "pay", tokens["pay_old"]).outcome == "not_found"
    assert directory.link(alice, "alice@example.com", "pay", "B" * 22).outcome == "not_found"
    assert directory.link(alice, "alice@example.com", "pay", "not a token").outcome == "not_found"
    assert directory.link(alice, "alice@example.com", "quote", tokens["pay"]).outcome == "not_found"
    assert directory.link(alice, "not an email", "pay", tokens["pay"]).outcome == "invalid"

    # A pay link grants that one invoice, never the customer's other orders.
    linked = directory.link(alice, "Alice@Example.com", "pay", tokens["pay"])
    assert (linked.outcome, linked.shop_id) == ("linked", TENANT_A)
    assert directory.link(alice, "alice@example.com", "pay", tokens["pay"]).outcome == "already"
    view = directory.view(alice, TENANT_A)
    assert view.full_history is False
    assert [(o.order_key, o.outstanding_minor) for o in view.orders] == [("CUSTACC-A1", 150000)]
    assert view.quotations == []
    assert "Private Name" not in view.model_dump_json()
    assert directory.view(alice, TENANT_B) is None
    assert directory.link(alice, "alice@example.com", "quote", tokens["quote"]).outcome == "linked"
    assert [q.quote_key for q in directory.view(alice, TENANT_A).quotations] == ["QT-CUSTACC"]

    # A customer is never a member: every staff route keeps refusing them.
    with pytest.raises(AuthorizationDenied):
        resolve(alice, str(TENANT_A))

    # Only a member who may manage leads invites; the invited email accepts once.
    staff = replace(authority_a(), role=MerchantRole.OPERATIONS)
    with pytest.raises(AuthorizationDenied):
        invites.invite(staff, CustomerInviteInput(customer_key="CUSTACC-BUYER"), "test")
    with pytest.raises(CustomerRejected):
        invites.invite(authority_b(), CustomerInviteInput(customer_key="CUSTACC-BUYER"), "test")
    created = invites.invite(authority_a(), CustomerInviteInput(customer_key="custacc-buyer",
                                                                email="Alice@Example.com"), "test")
    token = created.invite_url.rsplit("/", 1)[1]
    assert created.invite_url.startswith("https://app.example/my/join/")
    with tenant_transaction(engine, authority_a()) as connection:
        stored = connection.execute(text("SELECT token_hash FROM customer_invitations")).scalars().all()
    assert token not in stored and token_hash(token) in stored
    assert directory.link(mallory, "mallory@example.com", "invite", token).outcome == "wrong_email"
    assert directory.link(alice, "alice@example.com", "invite", token).outcome == "linked"
    assert directory.link(alice, "alice@example.com", "invite", token).outcome == "used"
    view = directory.view(alice, TENANT_A)
    assert view.full_history is True
    assert sorted(o.order_key for o in view.orders) == ["CUSTACC-A1", "CUSTACC-A2"]  # never CUSTACC-A3

    # A forwarded pay link exposes that invoice only.
    assert directory.link(mallory, "mallory@example.com", "pay", tokens["pay"]).outcome == "linked"
    view = directory.view(mallory, TENANT_A)
    assert (view.full_history, [o.order_key for o in view.orders]) == (False, ["CUSTACC-A1"])

    # From the customer area a document opens only through a grant and the shop's live link.
    assert directory.quotation(alice, TENANT_A, "QT-CUSTACC").quote_key == "QT-CUSTACC"
    assert directory.quotation(mallory, TENANT_A, "QT-CUSTACC") is None
    assert directory.invoice(mallory, TENANT_A, "CUSTACC-A1").outstanding_bdt == 1500
    alice_orders = {o.order_key: o.can_open for o in directory.view(alice, TENANT_A).orders}
    assert alice_orders == {"CUSTACC-A1": True, "CUSTACC-A2": False}  # A2 has no pay link
    assert directory.invoice(alice, TENANT_A, "CUSTACC-A2") is None
    assert directory.invoice(alice, TENANT_A, "CUSTACC-A3") is None  # another customer's
    assert directory.invoice(alice, TENANT_B, "CUSTACC-B1") is None  # another shop
    assert [q.can_open for q in directory.view(alice, TENANT_A).quotations] == [True]
    assert directory.accept_quotation(mallory, TENANT_A, "QT-CUSTACC") == "not_found"
    assert directory.accept_quotation(alice, TENANT_A, "QT-CUSTACC") == "accepted"
    assert directory.claim(alice, TENANT_A, "CUSTACC-A3", "cod", "", "").status == "not_found"
    assert directory.claim(mallory, TENANT_A, "CUSTACC-A1", "cod", "", "").status == "received"  # the shop's own pay rules apply

    # Shops stay apart: tenant B's link adds tenant B, with only its own order.
    assert directory.link(alice, "alice@example.com", "pay", tokens["pay_b"]).outcome == "linked"
    assert sorted(shop.shop_id for shop in directory.shops(alice)) == sorted([TENANT_A, TENANT_B])
    assert [o.order_key for o in directory.view(alice, TENANT_B).orders] == ["CUSTACC-B1"]

    # Members see only their own shop's grants and cannot create one themselves.
    with engine.begin() as connection:
        alice_links = connection.execute(text("""
            SELECT l.id FROM customer_links AS l JOIN identities AS i ON i.id = l.identity_id
             WHERE i.subject = 'customer-alice' AND l.tenant_id = :t
        """), {"t": TENANT_A}).scalars().all()
    assert len(alice_links) == 3  # pay link, quote link, invite
    with tenant_transaction(engine, authority_a()) as connection:
        assert connection.execute(text("SELECT count(*) FROM customer_links")).scalar_one() == 4
    with tenant_transaction(engine, authority_b()) as connection:
        assert connection.execute(text("SELECT count(*) FROM customer_links")).scalar_one() == 1
    with pytest.raises(DBAPIError):
        with tenant_transaction(engine, authority_a()) as connection:
            connection.execute(text("""
                INSERT INTO customer_links (id, tenant_id, identity_id, customer_id, linked_via)
                SELECT gen_random_uuid(), :t, id, :c, 'invite' FROM identities WHERE subject = 'customer-mallory'
            """), {"t": TENANT_A, "c": buyer})

    # The shop sees who can open this customer in the portal: the record and its documents.
    access = invites.access(authority_a(), customer_key="custacc-buyer")
    assert sorted((link.scope, link.document_key or "") for link in access.links) == [
        ("history", ""), ("order", "CUSTACC-A1"), ("order", "CUSTACC-A1"), ("quotation", "QT-CUSTACC")]
    assert access.invitations == []
    assert invites.access(authority_a(), customer_key="CUSTACC-OTHER").links == []
    assert invites.access(authority_b(), customer_key="CUSTACC-BUYER") is None
    assert invites.access(authority_a(), lead_key="LD-NOPE") is None

    # Revoking ends access on the next request; another shop cannot revoke it.
    with pytest.raises(CustomerRejected):
        invites.revoke_link(authority_b(), alice_links[0], "test")
    with pytest.raises(AuthorizationDenied):
        invites.revoke_link(staff, alice_links[0], "test")
    for link_id in alice_links:
        invites.revoke_link(authority_a(), link_id, "test")
    assert directory.view(alice, TENANT_A) is None
    assert [o.order_key for o in directory.view(mallory, TENANT_A).orders] == ["CUSTACC-A1"]  # her own grant stays
    assert [shop.shop_id for shop in directory.shops(alice)] == [TENANT_B]
    with pytest.raises(CustomerRejected):
        invites.revoke_link(authority_a(), alice_links[0], "test")

    # A forced sign-out also ends customer access.
    with engine.begin() as connection:
        connection.execute(text("UPDATE identities SET tokens_valid_after = CURRENT_TIMESTAMP + INTERVAL '1 minute' "
                                "WHERE subject = 'customer-alice'"))
    assert directory.shops(alice) == []
    assert directory.link(alice, "alice@example.com", "pay", tokens["pay"]).outcome == "denied"

    # Expired invitations stop working, and a revoked one cannot be used.
    late = invites.invite(authority_a(), CustomerInviteInput(customer_key="CUSTACC-OTHER"), "test")
    with engine.begin() as connection:
        connection.execute(text("UPDATE customer_invitations SET created_at = CURRENT_TIMESTAMP - INTERVAL '8 days', "
                                "expires_at = CURRENT_TIMESTAMP - INTERVAL '1 day' WHERE id = :i"), {"i": late.id})
    assert directory.link(mallory, "mallory@example.com", "invite", late.invite_url.rsplit("/", 1)[1]).outcome == "expired"
    with pytest.raises(CustomerRejected):
        invites.invite(authority_a(), CustomerInviteInput(lead_key="LD-NOPE"), "test")
    pending = invites.invite(authority_a(), CustomerInviteInput(customer_key="CUSTACC-OTHER"), "test")
    assert [i.id for i in invites.access(authority_a(), customer_key="CUSTACC-OTHER").invitations] == [pending.id]
    invites.revoke_invitation(authority_a(), pending.id, "test")
    assert directory.link(mallory, "mallory@example.com", "invite", pending.invite_url.rsplit("/", 1)[1]).outcome == "used"


def test_a_typed_phone_that_matches_a_lead_is_marked_not_verified(migrated_database, monkeypatch):
    from backend.app.inbox import DatabaseInbox
    from backend.app.leads import LeadInput
    from backend.app.widget import DatabaseWidgetChat, DatabaseWidgetSettings, WidgetSettingsInput, session_hash

    monkeypatch.setenv("BIZPILOT_TURNSTILE_SECRET", "x")
    settings, chat, inbox = (DatabaseWidgetSettings(migrated_database), DatabaseWidgetChat(migrated_database),
                             DatabaseInbox(migrated_database))
    now = settings.get(authority_a())
    saved = settings.save(authority_a(), WidgetSettingsInput(
        enabled=True, allowed_origins=["https://phone-check.example"], daily_message_cap=300,
        record_version=now.record_version), "test")

    def visit():
        return session_hash(chat.start(saved.public_key, "https://phone-check.example")[1])

    first, second, third = visit(), visit(), visit()
    assert chat.capture_lead(first, LeadInput(name="Real Buyer", phone="01755500077", source="widget")) == "saved"
    assert chat.capture_lead(second, LeadInput(name="Someone Else", phone="01755500077", source="widget")) == "saved"
    assert chat.capture_lead(third, LeadInput(name="New Person", phone="01755500088", source="widget")) == "saved"
    with migrated_database.begin() as connection:
        marks = dict(connection.execute(text(
            "SELECT session_token_hash, phone_matched FROM widget_sessions WHERE session_token_hash IN (:a, :b, :c)"),
            {"a": first, "b": second, "c": third}).all())
        lead_ids = connection.execute(text(
            "SELECT DISTINCT lead_id FROM widget_sessions WHERE session_token_hash IN (:a, :b)"),
            {"a": first, "b": second}).scalars().all()
        notes = connection.execute(text(
            "SELECT detail FROM lead_events WHERE lead_id = :l AND kind = 'message'"),
            {"l": lead_ids[0]}).scalars().all()
    # The same open lead keeps one record, but the second chat is marked: anyone can type a number.
    assert marks == {first: False, second: True, third: False} and len(lead_ids) == 1
    assert any("(not verified)" in note for note in notes)
    assert chat.reply(second, "A person will reply.", "discount")
    ticket, = [t for t in inbox.view(authority_a()).tickets if t.customer_name == "Real Buyer"]
    assert ticket.phone_unverified is True


def test_a_signed_in_customer_chats_as_their_own_lead(migrated_database, monkeypatch):
    from backend.app.customers import CustomerDirectory, DatabaseCustomerInvites
    from backend.app.inbox import DatabaseInbox
    from backend.app.pay_links import new_token, token_hash
    from backend.app.widget import DatabaseWidgetChat, DatabaseWidgetSettings, WidgetSettingsInput, session_hash

    monkeypatch.setenv("BIZPILOT_TURNSTILE_SECRET", "x")
    engine = migrated_database
    now = datetime.now(timezone.utc)
    carol = VerifiedIdentity("https://identity.example", "customer-carol", now, now)
    dave = VerifiedIdentity("https://identity.example", "customer-dave", now, now)
    directory, chat, inbox = CustomerDirectory(engine), DatabaseWidgetChat(engine), DatabaseInbox(engine)
    settings = DatabaseWidgetSettings(engine)
    customer, order, pay = UUID(int=0xC4A1), UUID(int=0xC4A2), new_token()
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO customers (id, tenant_id, customer_key, display_name, source_reference, source_version, observed_at)
            VALUES (:c, :t, 'CHAT-BUYER', 'Carol Private', 'test', 'v1', CURRENT_TIMESTAMP)
        """), {"c": customer, "t": TENANT_A})
        connection.execute(text("""
            INSERT INTO orders (id, tenant_id, customer_id, order_key, order_date, status, total_amount_minor,
                amount_received_minor, source_reference, source_version, observed_at)
            VALUES (:o, :t, :c, 'CHAT-O1', DATE '2027-06-01', 'confirmed', 120000, 0, 'test', 'v1', CURRENT_TIMESTAMP)
        """), {"o": order, "t": TENANT_A, "c": customer})
        connection.execute(text("""
            INSERT INTO invoice_links (id, tenant_id, order_id, token_hash, created_by_membership_id, expires_at)
            VALUES (gen_random_uuid(), :t, :o, :h, :m, CURRENT_TIMESTAMP + INTERVAL '1 day')
        """), {"t": TENANT_A, "o": order, "h": token_hash(pay), "m": MEMBERSHIP_A})
    assert directory.link(carol, "carol@example.com", "pay", pay).outcome == "linked"

    def widget(enabled):
        current = settings.get(authority_a())
        origins = current.allowed_origins or ["https://chat-test.example"]
        return settings.save(authority_a(), WidgetSettingsInput(
            enabled=enabled, allowed_origins=origins, daily_message_cap=300,
            record_version=current.record_version), "test")

    # Only a login with a grant here, and only while the shop's chat is on.
    assert directory.chat_start(dave, TENANT_A) == ("not_found", "") and directory.chats(dave, TENANT_A) is None
    widget(False)
    assert directory.chat_start(carol, TENANT_A)[0] == "off" and directory.chats(carol, TENANT_A).available is False
    saved = widget(True)
    status, token = directory.chat_start(carol, TENANT_A)
    assert status == "started" and directory.chat_start(carol, TENANT_B)[0] == "not_found"
    assert directory.chat_start(carol, TENANT_A)[0] == "started"  # a second chat keeps the same lead
    with engine.begin() as connection:
        leads = connection.execute(text("""
            SELECT DISTINCT s.lead_id, l.customer_id, l.display_name FROM widget_sessions AS s
              JOIN leads AS l ON l.tenant_id = s.tenant_id AND l.id = s.lead_id
              JOIN identities AS i ON i.id = s.identity_id WHERE i.subject = 'customer-carol'
        """)).all()
        grants = connection.execute(text("""
            SELECT linked_via FROM customer_links AS l JOIN identities AS i ON i.id = l.identity_id
             WHERE i.subject = 'customer-carol' AND l.revoked_at IS NULL ORDER BY linked_via
        """)).scalars().all()
    # A pay link alone never ties the chat to the shop's customer record: only an invitation does.
    assert len(leads) == 1 and leads[0].customer_id is None and leads[0].display_name == "carol@example.com"
    assert grants == ["chat", "pay_link"]

    # The session is theirs alone.
    assert directory.chat_owns(carol, TENANT_A, token) and not directory.chat_owns(dave, TENANT_A, token)
    assert not directory.chat_owns(carol, TENANT_B, token)
    session = session_hash(token)
    assert chat.receive(session, "amar order?")["status"] == "ok" and chat.reply(session, "Seen.", "human_requested")
    assert [m.role for m in directory.chats(carol, TENANT_A).messages] == ["customer", "agent"]

    # The agent may read this customer's own orders; a guest chat reads nothing.
    mine = chat.my_orders(session)
    assert [o["order_key"] for o in mine["orders"]] == ["CHAT-O1"] and "Carol Private" not in str(mine)
    guest = session_hash(chat.start(saved.public_key, saved.allowed_origins[0])[1])
    assert chat.my_orders(guest) is None

    # Members see the chat as from a signed-in customer.
    ticket, = [t for t in inbox.view(authority_a()).tickets if t.customer_name == "carol@example.com"]
    assert ticket.verified_customer is True

    # Taking access away ends the chat and its reads.
    with engine.begin() as connection:
        links = connection.execute(text("""
            SELECT l.id FROM customer_links AS l JOIN identities AS i ON i.id = l.identity_id
             WHERE i.subject = 'customer-carol' AND l.revoked_at IS NULL
        """)).scalars().all()
    for link_id in links:
        DatabaseCustomerInvites(engine).revoke_link(authority_a(), link_id, "test")
    assert not directory.chat_owns(carol, TENANT_A, token) and directory.chat_start(carol, TENANT_A)[0] == "not_found"
    assert chat.my_orders(session) is None
