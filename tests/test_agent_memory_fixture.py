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
