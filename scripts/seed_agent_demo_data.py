"""Seed synthetic agent demo data (after November facts): Business Memory interactions
and order line items for product-level sales.

Run after ``seed_november_demo_business_facts.py --action execute``. Uses the same
TLS Supabase migration URL rules and removes the migration credential afterwards.
"""

from __future__ import annotations

import argparse
import csv
import json

import psycopg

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
            else:
                count = connection.execute(
                    "SELECT COUNT(*) FROM customer_interactions WHERE tenant_id = %s", (workspace_id,),
                ).fetchone()[0]
                items = connection.execute(
                    "SELECT COUNT(*) FROM order_items WHERE tenant_id = %s", (workspace_id,),
                ).fetchone()[0]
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
    print(f"Agent demo data {args.action} completed: {count} interactions, {items} order items.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
