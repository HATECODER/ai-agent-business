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


def test_booking_fixtures_fit_shop_hours_and_match_the_unit_test_calendar():
    from backend.app.bookings import clashes, parse_time, within_hours
    from backend.tests.test_bookings import APPOINTMENTS, SERVICES
    from scripts.seed_agent_demo_data import (
        EXPECTED_APPOINTMENTS,
        EXPECTED_SERVICES,
        appointment_times,
        appointments,
        services,
    )

    durations = {r["service_key"]: int(r["duration_minutes"]) for r in services()}
    customers = {r["customer_key"]: r["display_name"] for r in _rows("customers.csv")}
    rows = appointments()
    assert (len(durations), len(rows)) == (EXPECTED_SERVICES, EXPECTED_APPOINTMENTS)
    assert [(s.service_key, s.duration_minutes, s.price_minor) for s in SERVICES] == [
        (r["service_key"], int(r["duration_minutes"]), int(r["price_bdt"]) * 100) for r in services()]
    expected = []
    for row in rows:
        day = datetime.fromisoformat(row["date"]).date()
        assert within_hours(day, parse_time(row["start_time"]), durations[row["service_key"]])
        assert row["status"] in {"booked", "completed", "cancelled", "no_show"}
        assert row["customer_key"] in customers if row["customer_key"] else row["customer_name"]
        start, end = appointment_times(row, durations[row["service_key"]])
        name = customers[row["customer_key"]] if row["customer_key"] else row["customer_name"]
        expected.append((row["appointment_key"], row["service_key"], name, start, end, row["status"]))
    assert sorted(expected) == sorted(
        (a.appointment_key, a.service_key, a.customer_name, a.starts_at, a.ends_at, a.status)
        for a in APPOINTMENTS)
    # The seeded calendar never double-books the shop.
    for a in APPOINTMENTS:
        assert not clashes(APPOINTMENTS, a.starts_at, a.ends_at, a.appointment_key) or a.status != "booked"


def test_payments_reconcile_with_orders_and_costs_match_preferred_suppliers():
    from scripts.seed_agent_demo_data import (
        EXPECTED_COSTED_VARIANTS,
        EXPECTED_PAYMENTS,
        payments,
        supplier_products,
        variant_costs,
    )

    orders = {r["order_key"]: r for r in _rows("orders.csv")}
    rows = payments()
    assert len(rows) == EXPECTED_PAYMENTS
    paid: dict[str, int] = {}
    for row in rows:
        order = orders[row["order_key"]]
        assert row["method"] in {"cash", "bkash", "nagad", "card", "bank", "other"}
        assert int(row["amount_bdt"]) > 0 and row["paid_on"] >= order["order_date"]
        paid[row["order_key"]] = paid.get(row["order_key"], 0) + int(row["amount_bdt"])
    # Payment events add up to each order's recorded amount received: the old order-cohort
    # receipts and the new cash-flow view never disagree about totals.
    for key, order in orders.items():
        assert paid.get(key, 0) == int(order["amount_received_bdt"]), key
    costs = {r["sku"]: r["cost_price_bdt"] for r in variant_costs()}
    preferred = {r["sku"]: r["unit_cost_bdt"] for r in supplier_products() if r["preferred"] == "true"}
    assert len(costs) == EXPECTED_COSTED_VARIANTS and costs == preferred
    assert set(costs) == {r["sku"] for r in _rows("inventory.csv")}


def test_invoice_unit_fixture_matches_the_demo_order():
    from backend.tests.test_invoices import ORD_002

    order = {r["order_key"]: r for r in _rows("orders.csv")}["ORD-002"]
    lines = [r for r in _rows("order_items.csv") if r["order_key"] == "ORD-002"]
    paid = [r for r in _rows("payments.csv") if r["order_key"] == "ORD-002"]
    assert (ORD_002.total_bdt, ORD_002.received_bdt) == (
        int(order["total_amount_bdt"]), int(order["amount_received_bdt"]))
    assert [(l.sku, l.quantity, l.unit_price_bdt) for l in ORD_002.lines] == [
        (r["sku"], int(r["quantity"]), int(r["unit_price_bdt"])) for r in lines]
    assert [(p.payment_key, p.amount_bdt, p.method) for p in ORD_002.payments] == [
        (r["payment_key"], int(r["amount_bdt"]), r["method"]) for r in paid]


def test_people_fixtures_are_consistent_with_policy_and_tasks():
    from datetime import date

    from scripts.seed_agent_demo_data import (
        EXPECTED_ATTENDANCE,
        EXPECTED_EMPLOYEES,
        EXPECTED_LEAVE,
        attendance,
        employees,
        hr_policy_text,
        leave_requests,
    )

    staff = {r["employee_key"]: r for r in employees()}
    assert len(staff) == EXPECTED_EMPLOYEES
    assert {r["name"] for r in staff.values()} >= {
        r["assignee"] for r in _rows("task_assignments.csv") if r["assignee"]}
    rows = attendance()
    assert len(rows) == EXPECTED_ATTENDANCE
    assert all(r["employee_key"] in staff and r["status"] in {"present", "late", "absent", "leave"}
               for r in rows)
    assert all((r["check_in"] > "10:15") == (r["status"] == "late") for r in rows if r["check_in"])
    leave = leave_requests()
    assert len(leave) == EXPECTED_LEAVE
    for row in leave:
        days = (date.fromisoformat(row["end_date"]) - date.fromisoformat(row["start_date"])).days + 1
        assert row["employee_key"] in staff and 1 <= days <= 30
    # Attendance shows "leave" exactly on approved leave days in the recorded week.
    on_leave = {(r["employee_key"], r["work_date"]) for r in rows if r["status"] == "leave"}
    assert on_leave == {("EMP-003", "2026-10-29")}
    policy = hr_policy_text()
    assert 20 <= len(policy) <= 6000 and "10:15" in policy
    assert all(word not in policy.casefold() for word in ("salary amount", "nid number"))


def test_hiring_fixtures_hold_work_facts_only():
    from scripts.seed_agent_demo_data import (
        EXPECTED_APPLICANTS,
        EXPECTED_OPENINGS,
        applicants,
        job_openings,
    )

    openings = {r["opening_key"]: r for r in job_openings()}
    rows = applicants()
    assert (len(openings), len(rows)) == (EXPECTED_OPENINGS, EXPECTED_APPLICANTS)
    assert all(r["opening_key"] in openings and r["applied_on"] >= openings[r["opening_key"]]["opened_on"]
               for r in rows)
    assert all(r["name"].startswith("Applicant ") for r in rows)  # synthetic people only
    forbidden = ("age", "gender", "religion", "married", "marital", "photo", "nid", "date_of_birth")
    assert not set(rows[0]) & set(forbidden)
    text = " ".join(" ".join(r.values()) for r in rows).casefold()
    assert not any(f" {word} " in f" {text} " for word in ("muslim", "hindu", "female", "male"))


def test_task_history_fixture_tells_the_performance_story():
    from datetime import datetime

    from scripts.seed_agent_demo_data import (
        EXPECTED_TASK_HISTORY,
        TASK_HISTORY_REFERENCE,
        employees,
        task_assignments,
        task_history,
    )
    from scripts.seed_november_demo_business_facts import SOURCE_REFERENCE

    rows = task_history()
    assert len(rows) == EXPECTED_TASK_HISTORY and TASK_HISTORY_REFERENCE != SOURCE_REFERENCE
    keys = {r["task_key"] for r in rows}
    assert len(keys) == len(rows) and not keys & {r["task_key"] for r in task_assignments()}
    names = {r["name"] for r in employees()}
    # One helper with no employee record shows that unmatched assignees are reported.
    assert {r["assignee"] for r in rows} - names == {"Mitu"}
    for row in rows:
        done = datetime.fromisoformat(row["completed_at"])
        assert done.utcoffset() is not None and done.date().isoformat() <= "2026-11-01"
    assert not {"score", "rating", "rank", "salary", "bonus"} & set(rows[0])
