"""Seed synthetic agent demo data (after November facts): Business Memory interactions,
order line items for product-level sales, the demo business profile, task
assignees/due dates, starting workflow rules, suppliers with purchase costs, and
a service list with appointments, dated payments, variant cost prices, and
employees with attendance, leave and an HR policy, job openings with applicants, and
an October history of completed staff tasks.

Run after ``seed_november_demo_business_facts.py --action execute``. Uses the same
TLS Supabase migration URL rules and removes the migration credential afterwards.
"""

from __future__ import annotations

import argparse
import csv
import json

from datetime import date, timedelta

import psycopg

from backend.app.bookings import local_start, parse_time
from backend.app.business_profile import BusinessProfileInput
from backend.app.workflows import validate_params
from scripts.seed_november_demo_business_facts import (
    FIXTURE_DIR,
    SOURCE_REFERENCE,
    _configuration,
    _migrate,
    _remove_migration_credential,
    _stable_id,
)

EXPECTED_INTERACTIONS = 8
EXPECTED_ORDER_ITEMS = 14
EXPECTED_ASSIGNED_TASKS = 3
EXPECTED_SUPPLIER_LINKS = 13
EXPECTED_SERVICES = 4
EXPECTED_APPOINTMENTS = 6
EXPECTED_PAYMENTS = 8
EXPECTED_COSTED_VARIANTS = 12
EXPECTED_EMPLOYEES = 3
EXPECTED_ATTENDANCE = 21
EXPECTED_LEAVE = 4
EXPECTED_OPENINGS = 3
EXPECTED_APPLICANTS = 7
EXPECTED_TASK_HISTORY = 15
# Own reference so the November facts seed keeps verifying exactly its 5 tasks.
TASK_HISTORY_REFERENCE = "bizpilot-agent-demo-task-history"


def _interactions() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "interactions.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _order_items() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "order_items.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _catalog() -> dict[str, dict[str, str]]:
    with (FIXTURE_DIR / "inventory.csv").open(encoding="utf-8-sig", newline="") as handle:
        return {row["sku"]: row for row in csv.DictReader(handle)}


def seed_order_items(connection: psycopg.Connection, workspace_id, version: str) -> int:
    catalog = _catalog()
    for row in _order_items():
        product = catalog[row["sku"]]
        variant = connection.execute(
            "SELECT id FROM product_variants WHERE tenant_id = %s AND sku = %s",
            (workspace_id, row["sku"]),
        ).fetchone()
        quantity, unit = int(row["quantity"]), int(row["unit_price_bdt"]) * 100
        connection.execute(
            """
            INSERT INTO order_items
                (id, tenant_id, order_id, line_no, variant_id, sku, product_name, variant_name,
                 quantity, unit_price_minor, line_total_minor, source_reference, source_version)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, order_id, line_no) DO UPDATE SET
                variant_id = EXCLUDED.variant_id, sku = EXCLUDED.sku,
                product_name = EXCLUDED.product_name, variant_name = EXCLUDED.variant_name,
                quantity = EXCLUDED.quantity, unit_price_minor = EXCLUDED.unit_price_minor,
                line_total_minor = EXCLUDED.line_total_minor, source_version = EXCLUDED.source_version
            """,
            (
                _stable_id(workspace_id, "order_item", f"{row['order_key']}:{row['line_no']}"),
                workspace_id, _stable_id(workspace_id, "order", row["order_key"]),
                int(row["line_no"]), variant[0] if variant else None, row["sku"],
                product["product_name"], product["variant_name"], quantity, unit, quantity * unit,
                SOURCE_REFERENCE, version,
            ),
        )
    return connection.execute(
        "SELECT COUNT(*) FROM order_items WHERE tenant_id = %s AND source_reference = %s",
        (workspace_id, SOURCE_REFERENCE),
    ).fetchone()[0]


def task_assignments() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "task_assignments.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def seed_task_assignments(connection: psycopg.Connection, workspace_id) -> int:
    for row in task_assignments():
        connection.execute(
            "UPDATE tasks SET assignee = %s, due_date = %s WHERE tenant_id = %s AND task_key = %s",
            (row["assignee"] or None, row["due_date"] or None, workspace_id, row["task_key"]),
        )
    return _assigned_count(connection, workspace_id)


def _assigned_count(connection: psycopg.Connection, workspace_id) -> int:
    keys = [row["task_key"] for row in task_assignments() if row["assignee"]]
    return connection.execute(
        "SELECT COUNT(*) FROM tasks WHERE tenant_id = %s AND task_key = ANY(%s) AND assignee IS NOT NULL",
        (workspace_id, keys),
    ).fetchone()[0]


def suppliers() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "suppliers.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def supplier_products() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "supplier_products.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def seed_suppliers(connection: psycopg.Connection, workspace_id, version: str) -> int:
    for row in suppliers():
        connection.execute(
            """
            INSERT INTO suppliers (id, tenant_id, supplier_key, name, phone, lead_time_days,
                payment_terms, source_reference, source_version)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, supplier_key) DO UPDATE SET
                name = EXCLUDED.name, phone = EXCLUDED.phone,
                lead_time_days = EXCLUDED.lead_time_days, payment_terms = EXCLUDED.payment_terms,
                source_version = EXCLUDED.source_version
            """,
            (_stable_id(workspace_id, "supplier", row["supplier_key"]), workspace_id,
             row["supplier_key"], row["name"], row["phone"], int(row["lead_time_days"]),
             row["payment_terms"], SOURCE_REFERENCE, version),
        )
    for row in supplier_products():
        variant = connection.execute(
            "SELECT id FROM product_variants WHERE tenant_id = %s AND sku = %s",
            (workspace_id, row["sku"]),
        ).fetchone()
        if variant is None:
            raise RuntimeError(f"Unknown SKU in supplier_products.csv: {row['sku']}.")
        connection.execute(
            """
            INSERT INTO supplier_products (tenant_id, supplier_id, variant_id, unit_cost_minor,
                min_order_qty, preferred)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, supplier_id, variant_id) DO UPDATE SET
                unit_cost_minor = EXCLUDED.unit_cost_minor,
                min_order_qty = EXCLUDED.min_order_qty, preferred = EXCLUDED.preferred,
                updated_at = CURRENT_TIMESTAMP
            """,
            (workspace_id, _stable_id(workspace_id, "supplier", row["supplier_key"]), variant[0],
             int(row["unit_cost_bdt"]) * 100, int(row["min_order_qty"]),
             row["preferred"].strip().lower() == "true"),
        )
    return _supplier_link_count(connection, workspace_id)


def _supplier_link_count(connection: psycopg.Connection, workspace_id) -> int:
    return connection.execute(
        "SELECT COUNT(*) FROM supplier_products WHERE tenant_id = %s", (workspace_id,),
    ).fetchone()[0]


def services() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "services.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def appointments() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "appointments.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def appointment_times(row: dict[str, str], minutes: int):
    """Fixture rows hold Asia/Dhaka wall-clock times; the table stores timestamptz."""
    start = local_start(date.fromisoformat(row["date"]), parse_time(row["start_time"]))
    return start, start + timedelta(minutes=minutes)


def seed_bookings(connection: psycopg.Connection, workspace_id, version: str) -> tuple[int, int]:
    durations = {}
    for row in services():
        durations[row["service_key"]] = int(row["duration_minutes"])
        connection.execute(
            """
            INSERT INTO services (id, tenant_id, service_key, name, duration_minutes, price_minor,
                source_reference, source_version)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, service_key) DO UPDATE SET
                name = EXCLUDED.name, duration_minutes = EXCLUDED.duration_minutes,
                price_minor = EXCLUDED.price_minor, source_version = EXCLUDED.source_version
            """,
            (_stable_id(workspace_id, "service", row["service_key"]), workspace_id,
             row["service_key"], row["name"], int(row["duration_minutes"]),
             int(row["price_bdt"]) * 100, SOURCE_REFERENCE, version),
        )
    names = {row["customer_key"]: row["display_name"] for row in _customers()}
    for row in appointments():
        key = row["customer_key"].strip()
        start, end = appointment_times(row, durations[row["service_key"]])
        connection.execute(
            """
            INSERT INTO appointments (id, tenant_id, appointment_key, service_id, customer_id,
                customer_name, starts_at, ends_at, status, note, source_reference)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, appointment_key) DO UPDATE SET
                starts_at = EXCLUDED.starts_at, ends_at = EXCLUDED.ends_at,
                status = EXCLUDED.status, note = EXCLUDED.note
            """,
            (_stable_id(workspace_id, "appointment", row["appointment_key"]), workspace_id,
             row["appointment_key"], _stable_id(workspace_id, "service", row["service_key"]),
             _stable_id(workspace_id, "customer", key) if key else None,
             names[key] if key else row["customer_name"], start, end, row["status"],
             row["note"], SOURCE_REFERENCE),
        )
    return _booking_counts(connection, workspace_id)


def _customers() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "customers.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _booking_counts(connection: psycopg.Connection, workspace_id) -> tuple[int, int]:
    return (
        connection.execute("SELECT COUNT(*) FROM services WHERE tenant_id = %s",
                           (workspace_id,)).fetchone()[0],
        connection.execute("SELECT COUNT(*) FROM appointments WHERE tenant_id = %s "
                           "AND source_reference = %s",
                           (workspace_id, SOURCE_REFERENCE)).fetchone()[0],
    )


def payments() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "payments.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def variant_costs() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "variant_costs.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def seed_money(connection: psycopg.Connection, workspace_id, version: str) -> tuple[int, int]:
    for row in payments():
        connection.execute(
            """
            INSERT INTO payments (id, tenant_id, payment_key, order_id, paid_on, amount_minor,
                method, source_reference, source_version)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, payment_key) DO UPDATE SET
                paid_on = EXCLUDED.paid_on, amount_minor = EXCLUDED.amount_minor,
                method = EXCLUDED.method, source_version = EXCLUDED.source_version
            """,
            (_stable_id(workspace_id, "payment", row["payment_key"]), workspace_id,
             row["payment_key"], _stable_id(workspace_id, "order", row["order_key"]),
             row["paid_on"], int(row["amount_bdt"]) * 100, row["method"], SOURCE_REFERENCE,
             version),
        )
    for row in variant_costs():
        updated = connection.execute(
            "UPDATE product_variants SET cost_price_minor = %s WHERE tenant_id = %s AND sku = %s",
            (int(row["cost_price_bdt"]) * 100, workspace_id, row["sku"]),
        ).rowcount
        if updated != 1:
            raise RuntimeError(f"Unknown SKU in variant_costs.csv: {row['sku']}.")
    return _money_counts(connection, workspace_id)


def _money_counts(connection: psycopg.Connection, workspace_id) -> tuple[int, int]:
    return (
        connection.execute("SELECT COUNT(*) FROM payments WHERE tenant_id = %s",
                           (workspace_id,)).fetchone()[0],
        connection.execute("SELECT COUNT(*) FROM product_variants WHERE tenant_id = %s "
                           "AND cost_price_minor IS NOT NULL", (workspace_id,)).fetchone()[0],
    )


def _csv(name: str) -> list[dict[str, str]]:
    with (FIXTURE_DIR / name).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def employees() -> list[dict[str, str]]:
    return _csv("employees.csv")


def attendance() -> list[dict[str, str]]:
    return _csv("attendance.csv")


def leave_requests() -> list[dict[str, str]]:
    return _csv("leave_requests.csv")


def hr_policy_text() -> str:
    return (FIXTURE_DIR / "hr_policy.md").read_text(encoding="utf-8").strip()


def seed_people(connection: psycopg.Connection, workspace_id, version: str) -> tuple[int, int, int]:
    for row in employees():
        connection.execute(
            """
            INSERT INTO employees (id, tenant_id, employee_key, name, role_title, phone,
                joined_on, annual_leave_days, source_reference, source_version)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, employee_key) DO UPDATE SET
                name = EXCLUDED.name, role_title = EXCLUDED.role_title, phone = EXCLUDED.phone,
                joined_on = EXCLUDED.joined_on, annual_leave_days = EXCLUDED.annual_leave_days,
                source_version = EXCLUDED.source_version
            """,
            (_stable_id(workspace_id, "employee", row["employee_key"]), workspace_id,
             row["employee_key"], row["name"], row["role_title"], row["phone"], row["joined_on"],
             int(row["annual_leave_days"]), SOURCE_REFERENCE, version),
        )
    for row in attendance():
        connection.execute(
            """
            INSERT INTO attendance (tenant_id, employee_id, work_date, status, check_in,
                source_reference)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, employee_id, work_date) DO UPDATE SET
                status = EXCLUDED.status, check_in = EXCLUDED.check_in
            """,
            (workspace_id, _stable_id(workspace_id, "employee", row["employee_key"]),
             row["work_date"], row["status"], row["check_in"] or None, SOURCE_REFERENCE),
        )
    for row in leave_requests():
        days = (date.fromisoformat(row["end_date"]) - date.fromisoformat(row["start_date"])).days + 1
        connection.execute(
            """
            INSERT INTO leave_requests (id, tenant_id, request_key, employee_id, leave_type,
                start_date, end_date, days, status, reason, source_reference)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'approved', %s, %s)
            ON CONFLICT (tenant_id, request_key) DO UPDATE SET
                leave_type = EXCLUDED.leave_type, start_date = EXCLUDED.start_date,
                end_date = EXCLUDED.end_date, days = EXCLUDED.days, reason = EXCLUDED.reason
            """,
            (_stable_id(workspace_id, "leave", row["request_key"]), workspace_id,
             row["request_key"], _stable_id(workspace_id, "employee", row["employee_key"]),
             row["leave_type"], row["start_date"], row["end_date"], days, row["reason"],
             SOURCE_REFERENCE),
        )
    connection.execute(
        """
        INSERT INTO hr_policies (tenant_id, policy_text) VALUES (%s, %s)
        ON CONFLICT (tenant_id) DO UPDATE SET policy_text = EXCLUDED.policy_text,
            updated_at = CURRENT_TIMESTAMP
        """,
        (workspace_id, hr_policy_text()),
    )
    return _people_counts(connection, workspace_id)


def _people_counts(connection: psycopg.Connection, workspace_id) -> tuple[int, int, int]:
    def count(sql: str) -> int:
        return connection.execute(sql, (workspace_id, SOURCE_REFERENCE)).fetchone()[0]

    return (count("SELECT COUNT(*) FROM employees WHERE tenant_id = %s AND source_reference = %s"),
            count("SELECT COUNT(*) FROM attendance WHERE tenant_id = %s AND source_reference = %s"),
            count("SELECT COUNT(*) FROM leave_requests WHERE tenant_id = %s "
                  "AND source_reference = %s"))


def job_openings() -> list[dict[str, str]]:
    return _csv("job_openings.csv")


def applicants() -> list[dict[str, str]]:
    return _csv("applicants.csv")


def seed_hiring(connection: psycopg.Connection, workspace_id) -> tuple[int, int]:
    for row in job_openings():
        connection.execute(
            """
            INSERT INTO job_openings (id, tenant_id, opening_key, title, employment_type, location,
                duties, requirements, status, opened_on, source_reference)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, opening_key) DO UPDATE SET
                title = EXCLUDED.title, employment_type = EXCLUDED.employment_type,
                location = EXCLUDED.location, duties = EXCLUDED.duties,
                requirements = EXCLUDED.requirements, status = EXCLUDED.status,
                opened_on = EXCLUDED.opened_on
            """,
            (_stable_id(workspace_id, "opening", row["opening_key"]), workspace_id,
             row["opening_key"], row["title"], row["employment_type"], row["location"],
             row["duties"], row["requirements"], row["status"], row["opened_on"], SOURCE_REFERENCE),
        )
    for row in applicants():
        connection.execute(
            """
            INSERT INTO applicants (id, tenant_id, applicant_key, opening_id, name, phone, source,
                applied_on, stage, experience_years, skills, notes, source_reference)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, applicant_key) DO UPDATE SET
                opening_id = EXCLUDED.opening_id, name = EXCLUDED.name, phone = EXCLUDED.phone,
                source = EXCLUDED.source, applied_on = EXCLUDED.applied_on,
                stage = EXCLUDED.stage, experience_years = EXCLUDED.experience_years,
                skills = EXCLUDED.skills, notes = EXCLUDED.notes
            """,
            (_stable_id(workspace_id, "applicant", row["applicant_key"]), workspace_id,
             row["applicant_key"], _stable_id(workspace_id, "opening", row["opening_key"]),
             row["name"], row["phone"], row["source"], row["applied_on"], row["stage"],
             int(row["experience_years"]), row["skills"], row["notes"], SOURCE_REFERENCE),
        )
    return _hiring_counts(connection, workspace_id)


def _hiring_counts(connection: psycopg.Connection, workspace_id) -> tuple[int, int]:
    def count(sql: str) -> int:
        return connection.execute(sql, (workspace_id, SOURCE_REFERENCE)).fetchone()[0]

    return (count("SELECT COUNT(*) FROM job_openings WHERE tenant_id = %s AND source_reference = %s"),
            count("SELECT COUNT(*) FROM applicants WHERE tenant_id = %s AND source_reference = %s"))


def task_history() -> list[dict[str, str]]:
    return _csv("task_history.csv")


def seed_task_history(connection: psycopg.Connection, workspace_id, version: str) -> int:
    for row in task_history():
        connection.execute(
            """
            INSERT INTO tasks (id, tenant_id, task_key, title, category, priority, status,
                assignee, due_date, completed_at, updated_at, source_reference, source_version,
                observed_at)
            VALUES (%s, %s, %s, %s, %s, %s, 'completed', %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (tenant_id, task_key) DO UPDATE SET
                title = EXCLUDED.title, category = EXCLUDED.category,
                priority = EXCLUDED.priority, status = EXCLUDED.status,
                assignee = EXCLUDED.assignee, due_date = EXCLUDED.due_date,
                completed_at = EXCLUDED.completed_at, updated_at = EXCLUDED.updated_at,
                source_version = EXCLUDED.source_version
            """,
            (_stable_id(workspace_id, "task", row["task_key"]), workspace_id, row["task_key"],
             row["title"], row["category"], row["priority"], row["assignee"],
             row["due_date"] or None, row["completed_at"], row["completed_at"],
             TASK_HISTORY_REFERENCE, version),
        )
    return _task_history_count(connection, workspace_id)


def _task_history_count(connection: psycopg.Connection, workspace_id) -> int:
    return connection.execute(
        "SELECT COUNT(*) FROM tasks WHERE tenant_id = %s AND source_reference = %s "
        "AND status = 'completed'", (workspace_id, TASK_HISTORY_REFERENCE)).fetchone()[0]


def demo_workflow_rules() -> list[dict]:
    rules = json.loads((FIXTURE_DIR / "workflow_rules.json").read_text(encoding="utf-8"))
    for rule in rules:
        rule["params"] = validate_params(rule["rule_type"], rule["params"])
    return rules


def seed_workflow_rules(connection: psycopg.Connection, workspace_id) -> int:
    """Insert starting rules only where the shop has none, so owner choices survive reseeding."""
    for rule in demo_workflow_rules():
        connection.execute(
            """
            INSERT INTO workflow_rules (tenant_id, rule_type, enabled, params)
            VALUES (%s, %s, %s, %s::jsonb)
            ON CONFLICT (tenant_id, rule_type) DO NOTHING
            """,
            (workspace_id, rule["rule_type"], rule["enabled"], json.dumps(rule["params"])),
        )
    return _rule_count(connection, workspace_id)


def _rule_count(connection: psycopg.Connection, workspace_id) -> int:
    return connection.execute(
        "SELECT COUNT(*) FROM workflow_rules WHERE tenant_id = %s", (workspace_id,),
    ).fetchone()[0]


def demo_profile() -> BusinessProfileInput:
    raw = json.loads((FIXTURE_DIR / "business_profile.json").read_text(encoding="utf-8"))
    return BusinessProfileInput.model_validate(raw)


def seed_profile(connection: psycopg.Connection, workspace_id) -> str:
    """Insert the demo profile only when the shop has none, so owner edits survive reseeding."""
    profile = demo_profile().model_dump()
    connection.execute(
        """
        INSERT INTO business_profiles (tenant_id, shop_name, tagline, tone, draft_language,
            channels, delivery_info, payment_methods, return_policy, contact_info, hashtags)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s)
        ON CONFLICT (tenant_id) DO NOTHING
        """,
        (workspace_id, profile["shop_name"], profile["tagline"], profile["tone"],
         profile["draft_language"], json.dumps(profile["channels"]), profile["delivery_info"],
         profile["payment_methods"], profile["return_policy"], profile["contact_info"],
         profile["hashtags"]),
    )
    return _profile_name(connection, workspace_id)


def _profile_name(connection: psycopg.Connection, workspace_id) -> str:
    row = connection.execute(
        "SELECT shop_name FROM business_profiles WHERE tenant_id = %s", (workspace_id,),
    ).fetchone()
    if row is None:
        raise RuntimeError("Business profile is missing.")
    return row[0]


def seed(connection: psycopg.Connection, workspace_id) -> int:
    version = json.loads((FIXTURE_DIR / "manifest.json").read_text(encoding="utf-8"))["fixture_version"]
    for row in _interactions():
        customer_id = _stable_id(workspace_id, "customer", row["customer_key"])
        connection.execute(
            """
            INSERT INTO customer_interactions
                (id, tenant_id, customer_id, interaction_key, occurred_at, channel, kind,
                 summary, source_reference, source_version)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, interaction_key) DO UPDATE SET
                occurred_at = EXCLUDED.occurred_at, channel = EXCLUDED.channel,
                kind = EXCLUDED.kind, summary = EXCLUDED.summary,
                source_version = EXCLUDED.source_version
            """,
            (
                _stable_id(workspace_id, "interaction", row["interaction_key"]), workspace_id,
                customer_id, row["interaction_key"], row["occurred_at"], row["channel"],
                row["kind"], row["summary"], SOURCE_REFERENCE, version,
            ),
        )
    return connection.execute(
        "SELECT COUNT(*) FROM customer_interactions WHERE tenant_id = %s AND source_reference = %s",
        (workspace_id, SOURCE_REFERENCE),
    ).fetchone()[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", choices=("execute", "verify"), default="verify")
    args = parser.parse_args(argv)
    remove_credential = False
    try:
        admin_url, workspace_id = _configuration()
        remove_credential = True
        if args.action == "execute":
            _migrate(admin_url)
        url = admin_url.replace("postgresql+psycopg://", "postgresql://", 1)
        with psycopg.connect(url, connect_timeout=10) as connection:
            version = json.loads((FIXTURE_DIR / "manifest.json").read_text(encoding="utf-8"))["fixture_version"]
            if args.action == "execute":
                count = seed(connection, workspace_id)
                items = seed_order_items(connection, workspace_id, version)
                shop = seed_profile(connection, workspace_id)
                assigned = seed_task_assignments(connection, workspace_id)
                rules = seed_workflow_rules(connection, workspace_id)
                links = seed_suppliers(connection, workspace_id, version)
                service_count, appointment_count = seed_bookings(connection, workspace_id, version)
                payment_count, costed = seed_money(connection, workspace_id, version)
                people = seed_people(connection, workspace_id, version)
                hiring = seed_hiring(connection, workspace_id)
                history = seed_task_history(connection, workspace_id, version)
            else:
                links = _supplier_link_count(connection, workspace_id)
                rules = _rule_count(connection, workspace_id)
                shop = _profile_name(connection, workspace_id)
                assigned = _assigned_count(connection, workspace_id)
                service_count, appointment_count = _booking_counts(connection, workspace_id)
                payment_count, costed = _money_counts(connection, workspace_id)
                people = _people_counts(connection, workspace_id)
                hiring = _hiring_counts(connection, workspace_id)
                history = _task_history_count(connection, workspace_id)
                count = connection.execute(
                    "SELECT COUNT(*) FROM customer_interactions WHERE tenant_id = %s", (workspace_id,),
                ).fetchone()[0]
                items = connection.execute(
                    "SELECT COUNT(*) FROM order_items WHERE tenant_id = %s", (workspace_id,),
                ).fetchone()[0]
            if links != EXPECTED_SUPPLIER_LINKS:
                raise RuntimeError(f"Expected {EXPECTED_SUPPLIER_LINKS} supplier links, found {links}.")
            if (service_count, appointment_count) != (EXPECTED_SERVICES, EXPECTED_APPOINTMENTS):
                raise RuntimeError(f"Expected {EXPECTED_SERVICES} services and "
                                   f"{EXPECTED_APPOINTMENTS} demo appointments, found "
                                   f"{service_count} and {appointment_count}.")
            if (payment_count, costed) != (EXPECTED_PAYMENTS, EXPECTED_COSTED_VARIANTS):
                raise RuntimeError(f"Expected {EXPECTED_PAYMENTS} payments and "
                                   f"{EXPECTED_COSTED_VARIANTS} costed variants, found "
                                   f"{payment_count} and {costed}.")
            if people != (EXPECTED_EMPLOYEES, EXPECTED_ATTENDANCE, EXPECTED_LEAVE):
                raise RuntimeError(f"Expected {EXPECTED_EMPLOYEES} employees, "
                                   f"{EXPECTED_ATTENDANCE} attendance rows and {EXPECTED_LEAVE} "
                                   f"leave records, found {people}.")
            if hiring != (EXPECTED_OPENINGS, EXPECTED_APPLICANTS):
                raise RuntimeError(f"Expected {EXPECTED_OPENINGS} job openings and "
                                   f"{EXPECTED_APPLICANTS} applicants, found {hiring}.")
            if history != EXPECTED_TASK_HISTORY:
                raise RuntimeError(f"Expected {EXPECTED_TASK_HISTORY} completed history tasks, "
                                   f"found {history}.")
            if rules != len(demo_workflow_rules()):
                raise RuntimeError(f"Expected {len(demo_workflow_rules())} workflow rules, found {rules}.")
            if assigned != EXPECTED_ASSIGNED_TASKS:
                raise RuntimeError(f"Expected {EXPECTED_ASSIGNED_TASKS} assigned tasks, found {assigned}.")
            if count != EXPECTED_INTERACTIONS:
                raise RuntimeError(f"Expected {EXPECTED_INTERACTIONS} interactions, found {count}.")
            if items != EXPECTED_ORDER_ITEMS:
                raise RuntimeError(f"Expected {EXPECTED_ORDER_ITEMS} order items, found {items}.")
            if args.action == "execute":
                connection.commit()
    except Exception as error:  # noqa: BLE001 - raw database errors stay private
        print(f"Agent demo data {args.action} failed.")
        print(str(error) if isinstance(error, RuntimeError) else "Raw error suppressed.")
        return 1
    finally:
        if remove_credential:
            _remove_migration_credential()
    print(f"Agent demo data {args.action} completed: {count} interactions, {items} order items, "
          f"profile '{shop}', {assigned} assigned tasks, {rules} workflow rules, {links} supplier links, "
          f"{service_count} services, {appointment_count} appointments, {payment_count} payments, "
          f"{costed} cost prices, {people[0]} employees, {hiring[1]} applicants, "
          f"{history} completed history tasks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
