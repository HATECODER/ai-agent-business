"""Seed synthetic Business Memory interactions for the agent demo (after November facts).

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


def _interactions() -> list[dict[str, str]]:
    with (FIXTURE_DIR / "interactions.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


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
            count = seed(connection, workspace_id) if args.action == "execute" else connection.execute(
                "SELECT COUNT(*) FROM customer_interactions WHERE tenant_id = %s",
                (workspace_id,),
            ).fetchone()[0]
            if count != EXPECTED_INTERACTIONS:
                raise RuntimeError(f"Expected {EXPECTED_INTERACTIONS} interactions, found {count}.")
            if args.action == "execute":
                connection.commit()
    except Exception as error:  # noqa: BLE001 - raw database errors stay private
        print(f"Agent memory demo {args.action} failed.")
        print(str(error) if isinstance(error, RuntimeError) else "Raw error suppressed.")
        return 1
    finally:
        if remove_credential:
            _remove_migration_credential()
    print(f"Agent memory demo {args.action} completed: {count} interactions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
