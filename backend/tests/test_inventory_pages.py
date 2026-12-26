"""Totals and searches must cover every stock row, not just the first page of 100."""

from datetime import date, datetime, timezone
from uuid import UUID

import pytest

from backend.app.agents.tools import TOOLS, AgentServices, ToolContext
from backend.app.authorization import MerchantRole, TenantAuthority
from backend.app.copilot import MAX_LISTED_SKUS, build_copilot_reader
from backend.app.inventory import (
    InventoryItem,
    InventoryPage,
    InventoryUnavailable,
    read_all_inventory,
)

AUTHORITY = TenantAuthority(
    identity_id="10000000-0000-0000-0000-000000000002",
    membership_id="10000000-0000-0000-0000-000000000003",
    tenant_id="10000000-0000-0000-0000-000000000001",
    role=MerchantRole.OWNER,
    permission_version=1,
)
TODAY = date(2026, 11, 1)


def item(number: int) -> InventoryItem:
    key = UUID(int=number)
    return InventoryItem(
        inventory_id=key, product_id=key, variant_id=key, location_id=key,
        product_name=f"Product {number}", variant_name="M", sku=f"SKU-{number:04d}",
        location_code="DHK", location_name="Dhaka", quantity=1, low_stock_threshold=5,
        is_low_stock=True, base_price_minor=100, currency="BDT", record_version=1,
        source_kind="manual", source_version="v1",
        observed_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
    )


ROWS = [item(number) for number in range(1, 251)]


def paged_reader(_authority, limit, after, _low_stock_only):
    rest = [row for row in ROWS if after is None or row.inventory_id > after]
    page = rest[:limit]
    return InventoryPage(items=page, limit=limit,
                         next_cursor=page[-1].inventory_id if len(rest) > limit else None)


def test_every_page_is_read_once():
    assert read_all_inventory(paged_reader, AUTHORITY) == ROWS


def test_an_oversized_inventory_fails_instead_of_looking_complete():
    def endless(_authority, limit, _after, _low):
        return InventoryPage(items=[ROWS[0]], next_cursor=ROWS[0].inventory_id, limit=limit)

    with pytest.raises(InventoryUnavailable):
        read_all_inventory(endless, AUTHORITY)


def test_agent_tools_count_and_find_rows_past_the_first_page():
    context = ToolContext(AUTHORITY, "inventory", TODAY, AgentServices(inventory=paged_reader))
    assert TOOLS["low_stock_items"].handler(context, {}).data["count"] == 250
    found = TOOLS["inventory_lookup"].handler(context, {"query": "SKU-0250"}).data
    assert [row["sku"] for row in found["items"]] == ["SKU-0250"]


def test_restock_answer_counts_everything_but_lists_a_few():
    answer = build_copilot_reader(paged_reader, None, None, None)(AUTHORITY, "What should I restock?", TODAY)
    assert answer.answer.startswith("250 product variants need attention")
    assert answer.answer.count("in stock") == MAX_LISTED_SKUS
    assert f"(+{250 - MAX_LISTED_SKUS})" in answer.answer
