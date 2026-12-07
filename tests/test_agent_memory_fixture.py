import csv
from datetime import datetime
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "demo_fixtures" / "november_v1"
KINDS = {"inquiry", "quotation_request", "complaint", "purchase_note", "follow_up"}
CHANNELS = {"facebook", "whatsapp", "instagram", "phone", "shop", "website"}


def _rows(name):
    with (FIXTURES / name).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def test_interactions_fixture_matches_migration_constraints():
    customers = {row["customer_key"] for row in _rows("customers.csv")}
    rows = _rows("interactions.csv")
    assert len(rows) == 8
    assert len({row["interaction_key"] for row in rows}) == len(rows)
    for row in rows:
        assert row["customer_key"] in customers
        assert row["kind"] in KINDS and row["channel"] in CHANNELS
        assert 0 < len(row["summary"]) <= 400
        assert datetime.fromisoformat(row["occurred_at"]).tzinfo is not None
    # The Business Memory demo story: CUST-002 contacted 4 times and is asking again.
    assert sum(row["customer_key"] == "CUST-002" for row in rows) == 4


def test_order_items_match_order_totals_and_catalog():
    skus = {row["sku"] for row in _rows("inventory.csv")}
    totals = {row["order_key"]: int(row["total_amount_bdt"]) for row in _rows("orders.csv")}
    sums: dict[str, int] = {}
    seen = set()
    for row in _rows("order_items.csv"):
        assert row["sku"] in skus
        assert int(row["quantity"]) > 0 and int(row["unit_price_bdt"]) > 0
        key = (row["order_key"], row["line_no"])
        assert key not in seen
        seen.add(key)
        sums[row["order_key"]] = sums.get(row["order_key"], 0) + int(row["quantity"]) * int(row["unit_price_bdt"])
    assert sums == totals
    assert len(seen) == 14


def test_business_profile_fixture_is_valid():
    from scripts.seed_agent_demo_data import demo_profile

    profile = demo_profile()
    assert profile.shop_name == "Nupur Fashion House"
    assert "bKash" in profile.payment_methods and profile.channels


def test_task_assignments_fixture_tells_the_demo_story():
    from scripts.seed_agent_demo_data import EXPECTED_ASSIGNED_TASKS, task_assignments

    open_tasks = {r["task_key"] for r in _rows("tasks.csv") if r["status"] != "completed"}
    rows = task_assignments()
    assert {r["task_key"] for r in rows} <= open_tasks
    assert sum(bool(r["assignee"]) for r in rows) == EXPECTED_ASSIGNED_TASKS
    due = {r["task_key"]: r["due_date"] for r in rows}
    # On the demo date 2026-11-01: TASK-001 due today, TASK-002 overdue.
    assert due["TASK-001"] == "2026-11-01" and due["TASK-002"] < "2026-11-01"


def test_workflow_rules_fixture_is_valid():
    from scripts.seed_agent_demo_data import demo_workflow_rules

    rules = {r["rule_type"]: r for r in demo_workflow_rules()}
    assert set(rules) == {"low_stock_task", "unpaid_reminder", "inactive_winback"}
    # Win-back starts off so the demo can show the agent proposing it.
    assert rules["low_stock_task"]["enabled"] and not rules["inactive_winback"]["enabled"]


def test_supplier_fixtures_cover_the_catalog_with_one_preferred_supplier_each():
    from scripts.seed_agent_demo_data import EXPECTED_SUPPLIER_LINKS, supplier_products, suppliers

    keys = {r["supplier_key"] for r in suppliers()}
    catalog = {r["sku"]: r for r in _rows("inventory.csv")}
    links = supplier_products()
    assert len(links) == EXPECTED_SUPPLIER_LINKS
    assert all(r["supplier_key"] in keys and r["sku"] in catalog for r in links)
    preferred = [r["sku"] for r in links if r["preferred"] == "true"]
    assert sorted(preferred) == sorted(catalog)  # exactly one preferred supplier per SKU
    for r in links:  # purchase cost is always below the selling price
        assert 0 < int(r["unit_cost_bdt"]) < float(catalog[r["sku"]]["base_price_bdt"])
    assert all("(demo)" in r["name"] for r in suppliers())
