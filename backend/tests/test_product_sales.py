from datetime import date

from backend.app.agents.registry import AGENTS_BY_ID
from backend.app.agents.tools import TOOLS
from backend.app.ai.runtime import build_context
from backend.app.business_facts import (
    CustomerValue,
    CustomerValueSummary,
    ProductSalesRow,
    ProductSalesSummary,
    SlowMover,
)
from backend.tests.test_agents import REF, authority, services

CALLS = []


def product_sales(_a, start, end):
    CALLS.append((start, end))
    return ProductSalesSummary(
        start_date=start, end_date=end,
        best_sellers=[
            ProductSalesRow(sku="BP-BEL-BLK", product="Leather Belt", variant="Black", units_sold=3,
                            order_count=2, revenue_bdt=2700, current_stock=6),
            ProductSalesRow(sku="BP-SCR-RED", product="Cotton Scarf", variant="Red", units_sold=2,
                            order_count=1, revenue_bdt=1300, current_stock=0),
        ],
        slow_movers=[SlowMover(sku="BP-SND-BRN-40", product="Casual Sandal", variant="Brown 40", current_stock=5)],
    )


def customer_value(_a, start, end):
    return CustomerValueSummary(start_date=start, end_date=end, customers=[
        CustomerValue(customer_key="CUST-001", order_count=2, revenue_bdt=3800, last_order_date=date(2026, 11, 1),
                      skus=["BP-BEL-BLK", "BP-CAP-GRN"], products=["Everyday Cap", "Leather Belt"]),
        CustomerValue(customer_key="CUST-002", order_count=1, revenue_bdt=2200, last_order_date=date(2026, 10, 1),
                      skus=["BP-CAP-GRN", "BP-KUR-BLU-L"], products=["Everyday Cap", "Everyday Kurti"]),
    ])


def ctx():
    svc = services()
    svc.product_sales = product_sales
    svc.customer_value = customer_value
    return build_context(authority(), "marketing", REF, svc)


def test_product_sales_window_and_sold_out_flag():
    CALLS.clear()
    result = TOOLS["product_sales"].handler(ctx(), {"days": 30})
    assert CALLS == [(date(2026, 10, 3), date(2026, 11, 1))]
    assert result.data["sold_out_best_sellers"] == ["BP-SCR-RED"]
    assert result.data["slow_movers"][0]["sku"] == "BP-SND-BRN-40"
    TOOLS["product_sales"].handler(ctx(), {"days": 9999})
    assert CALLS[-1][0] == date(2026, 5, 6)  # clamped to 180 days


def test_customer_segments_rank_and_product_filter():
    everyone = TOOLS["customer_segments"].handler(ctx(), {}).data
    assert [c["customer_key"] for c in everyone["customers"]] == ["CUST-001", "CUST-002"]
    kurti = TOOLS["customer_segments"].handler(ctx(), {"product_query": "kurti"}).data
    assert [c["customer_key"] for c in kurti["customers"]] == ["CUST-002"]
    caps = TOOLS["customer_segments"].handler(ctx(), {"product_query": "BP-CAP-GRN"}).data
    assert caps["count"] == 2
    assert TOOLS["customer_segments"].handler(ctx(), {"product_query": "sandal"}).data["count"] == 0


def test_growth_agents_have_sales_tools():
    for agent_id in ("marketing", "campaign", "ads", "content", "social_media"):
        assert "product_sales" in AGENTS_BY_ID[agent_id].tools, agent_id
    assert "customer_segments" in AGENTS_BY_ID["campaign"].tools
