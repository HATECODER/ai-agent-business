import csv
from dataclasses import replace
from datetime import date

from backend.app.agents.registry import AGENTS_BY_ID, can_open
from backend.app.ai.model import ModelReply, ToolCall
from backend.app.authorization import MerchantRole, require_permission
from backend.app.money import (
    MONEY_PERMISSION,
    ExpenseRow,
    PaymentRow,
    SoldLine,
    summarize_cash_flow,
    summarize_profit,
)
from backend.tests.test_agents import ScriptedModel, authority, run, services
from scripts.seed_agent_demo_data import payments, variant_costs
from scripts.seed_november_demo_business_facts import FIXTURE_DIR


def _rows(name):
    with (FIXTURE_DIR / name).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


ORDERS = {r["order_key"]: r for r in _rows("orders.csv")}
COSTS = {r["sku"]: int(r["cost_price_bdt"]) * 100 for r in variant_costs()}
NAMES = {r["sku"]: f"{r['product_name']} {r['variant_name']}" for r in _rows("inventory.csv")}
COUNTED = ("confirmed", "delivered")


def fixture_cash_flow(_authority, start, end):
    require_permission(_authority, MONEY_PERMISSION)
    paid = [PaymentRow(date.fromisoformat(r["paid_on"]), r["method"], int(r["amount_bdt"]) * 100)
            for r in payments() if start <= date.fromisoformat(r["paid_on"]) <= end]
    spent = [ExpenseRow(date.fromisoformat(r["expense_date"]), r["category"],
                        int(r["amount_bdt"]) * 100) for r in _rows("expenses.csv")
             if start <= date.fromisoformat(r["expense_date"]) <= end]
    owed = sum(int(o["total_amount_bdt"]) * 100 for o in ORDERS.values()
               if o["status"] in COUNTED and date.fromisoformat(o["order_date"]) <= end)
    owed -= sum(int(r["amount_bdt"]) * 100 for r in payments()
                if ORDERS[r["order_key"]]["status"] in COUNTED
                and date.fromisoformat(r["paid_on"]) <= end)
    return summarize_cash_flow(start, end, paid, spent, owed)


def fixture_profit(_authority, start, end):
    require_permission(_authority, MONEY_PERMISSION)
    lines = [SoldLine(r["sku"], NAMES[r["sku"]], int(r["quantity"]),
                      int(r["quantity"]) * int(r["unit_price_bdt"]) * 100, COSTS.get(r["sku"]))
             for r in _rows("order_items.csv")
             if ORDERS[r["order_key"]]["status"] in COUNTED
             and start <= date.fromisoformat(ORDERS[r["order_key"]]["order_date"]) <= end]
    spent = [ExpenseRow(date.fromisoformat(r["expense_date"]), r["category"],
                        int(r["amount_bdt"]) * 100) for r in _rows("expenses.csv")
             if start <= date.fromisoformat(r["expense_date"]) <= end]
    return summarize_profit(start, end, lines, spent)


def money_services():
    return replace(services(), cash_flow=fixture_cash_flow, profit=fixture_profit)


def test_last_seven_days_cash_flow_by_payment_date():
    summary = fixture_cash_flow(authority(), date(2026, 10, 26), date(2026, 11, 1))
    assert (summary.cash_in_bdt, summary.cash_out_bdt, summary.net_cash_bdt) == (5800, 1050, 4750)
    assert summary.cash_in_by_method == {"bkash": 2800, "cash": 3000}
    assert summary.cash_out_by_category == {"delivery": 500, "packaging": 300, "supplies": 250}
    assert summary.payment_count == 4 and summary.receivable_at_end_bdt == 1500
    assert [(d.date.isoformat(), d.cash_in_bdt, d.cash_out_bdt) for d in summary.days] == [
        ("2026-10-27", 1500, 0), ("2026-10-28", 800, 0), ("2026-10-31", 0, 250),
        ("2026-11-01", 3500, 800)]
    # Before the 1 Nov payments, more was still owed.
    assert fixture_cash_flow(authority(), date(2026, 10, 1), date(2026, 10, 31)).receivable_at_end_bdt == 0


def test_thirty_day_profit_uses_cost_prices():
    summary = fixture_profit(authority(), date(2026, 10, 3), date(2026, 11, 1))
    assert (summary.revenue_bdt, summary.cost_of_goods_bdt, summary.gross_profit_bdt) == (9300, 4490, 4810)
    assert summary.gross_margin_pct == 51.7
    assert (summary.expenses_bdt, summary.net_profit_bdt) == (1050, 3760)
    assert summary.lines_without_cost == 0
    assert [(p.sku, p.gross_profit_bdt) for p in summary.products] == [
        ("BP-BEL-BLK", 1500), ("BP-PAN-NVY-32", 1050), ("BP-CAP-GRN", 900),
        ("BP-SCR-RED", 700), ("BP-TS-BLK-M", 660)]


def test_uncosted_lines_are_reported_not_guessed():
    day = date(2026, 11, 1)
    summary = summarize_profit(day, day, [
        SoldLine("A", "Costed", 2, 100000, 30000), SoldLine("B", "No cost", 1, 50000, None)], [])
    assert summary.revenue_bdt == 1500 and summary.cost_of_goods_bdt == 600
    assert summary.gross_profit_bdt == 400 and summary.gross_margin_pct == 40.0
    assert summary.lines_without_cost == 1 and summary.revenue_without_cost_bdt == 500
    empty = summarize_profit(day, day, [], [])
    assert empty.gross_margin_pct == 0.0 and empty.net_profit_bdt == 0


def test_finance_agents_use_the_new_tools():
    assert {"profit_summary", "cash_flow"} <= set(AGENTS_BY_ID["finance"].tools)
    assert AGENTS_BY_ID["cashflow"].tools[0] == "cash_flow"
    assert not can_open(authority(MerchantRole.OPERATIONS), AGENTS_BY_ID["finance"])

    model = ScriptedModel(ModelReply(tool_calls=(ToolCall("c1", "profit_summary", {}),)),
                          ModelReply(content="Net profit BDT 3,760."))
    reply = run("finance", "Ei mashe profit koto holo?", model, money_services())
    content = [m["content"] for m in model.requests[-1].messages if m.get("role") == "tool"][0]
    assert '"net_profit_bdt": 3760' in content and "today's cost prices" in content
    assert reply.sources[0].value == "Profit: gross BDT 4,810, net BDT 3,760 (2026-10-03 to 2026-11-01)"

    model = ScriptedModel(ModelReply(tool_calls=(ToolCall("c1", "cash_flow", {"days": 1}),)),
                          ModelReply(content="BDT 3,500 in."))
    reply = run("cashflow", "Ajke koto taka ashlo?", model, money_services())
    assert reply.sources[0].value == "Cash flow: in BDT 3,500, out BDT 800 (2026-11-01 to 2026-11-01)"
