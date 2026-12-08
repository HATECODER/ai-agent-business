"""Cash flow by payment date and gross/net profit from cost prices.

SQL fetches the rows; the arithmetic is the plain functions below, so tests and
the database reader compute the same numbers. All money stays in minor units
(paisa) until the final BDT figures, which are whole taka.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.database import tenant_transaction

MONEY_PERMISSION = Permission.FINANCE_SUMMARY_READ
MAX_MONEY_DAYS = 366


class MoneyUnavailable(RuntimeError):
    """Payment or cost data could not be read."""


@dataclass(frozen=True)
class PaymentRow:
    paid_on: date
    method: str
    amount_minor: int


@dataclass(frozen=True)
class ExpenseRow:
    expense_date: date
    category: str
    amount_minor: int


@dataclass(frozen=True)
class SoldLine:
    sku: str
    product: str
    quantity: int
    line_total_minor: int
    unit_cost_minor: int | None


class CashDay(BaseModel):
    date: date
    cash_in_bdt: int
    cash_out_bdt: int


class CashFlowSummary(BaseModel):
    start_date: date
    end_date: date
    payment_count: int
    cash_in_bdt: int
    cash_in_by_method: dict[str, int]
    cash_out_bdt: int
    cash_out_by_category: dict[str, int]
    net_cash_bdt: int
    receivable_at_end_bdt: int
    days: list[CashDay]


class ProductProfit(BaseModel):
    sku: str
    product: str
    units: int
    revenue_bdt: int
    cost_bdt: int
    gross_profit_bdt: int
    margin_pct: float


class ProfitSummary(BaseModel):
    start_date: date
    end_date: date
    revenue_bdt: int
    cost_of_goods_bdt: int
    gross_profit_bdt: int
    gross_margin_pct: float
    expenses_bdt: int
    net_profit_bdt: int
    lines_without_cost: int
    revenue_without_cost_bdt: int
    products: list[ProductProfit]


CashFlowReader = Callable[[TenantAuthority, date, date], CashFlowSummary]
ProfitReader = Callable[[TenantAuthority, date, date], ProfitSummary]


def _bdt(minor: int) -> int:
    return minor // 100


def _pct(part: int, whole: int) -> float:
    return round(part * 100 / whole, 1) if whole else 0.0


def summarize_cash_flow(start: date, end: date, payments: list[PaymentRow],
                        expenses: list[ExpenseRow], receivable_minor: int) -> CashFlowSummary:
    by_method: dict[str, int] = {}
    by_category: dict[str, int] = {}
    days: dict[date, list[int]] = {}
    for p in payments:
        by_method[p.method] = by_method.get(p.method, 0) + p.amount_minor
        days.setdefault(p.paid_on, [0, 0])[0] += p.amount_minor
    for e in expenses:
        by_category[e.category] = by_category.get(e.category, 0) + e.amount_minor
        days.setdefault(e.expense_date, [0, 0])[1] += e.amount_minor
    cash_in, cash_out = sum(by_method.values()), sum(by_category.values())
    return CashFlowSummary(
        start_date=start, end_date=end, payment_count=len(payments),
        cash_in_bdt=_bdt(cash_in),
        cash_in_by_method={k: _bdt(v) for k, v in sorted(by_method.items())},
        cash_out_bdt=_bdt(cash_out),
        cash_out_by_category={k: _bdt(v) for k, v in sorted(by_category.items())},
        net_cash_bdt=_bdt(cash_in - cash_out), receivable_at_end_bdt=_bdt(receivable_minor),
        days=[CashDay(date=d, cash_in_bdt=_bdt(v[0]), cash_out_bdt=_bdt(v[1]))
              for d, v in sorted(days.items())],
    )


def summarize_profit(start: date, end: date, lines: list[SoldLine],
                     expenses: list[ExpenseRow]) -> ProfitSummary:
    products: dict[str, dict] = {}
    revenue = cost = uncosted_revenue = uncosted = 0
    for line in lines:
        revenue += line.line_total_minor
        entry = products.setdefault(line.sku, {"sku": line.sku, "product": line.product,
                                               "units": 0, "revenue": 0, "cost": 0})
        entry["units"] += line.quantity
        entry["revenue"] += line.line_total_minor
        if line.unit_cost_minor is None:
            uncosted += 1
            uncosted_revenue += line.line_total_minor
            continue
        line_cost = line.quantity * line.unit_cost_minor
        cost += line_cost
        entry["cost"] += line_cost
    # Gross profit only counts lines whose cost is known; uncosted revenue is reported apart.
    costed_revenue = revenue - uncosted_revenue
    gross = costed_revenue - cost
    spent = sum(e.amount_minor for e in expenses)
    rows = sorted((ProductProfit(
        sku=e["sku"], product=e["product"], units=e["units"], revenue_bdt=_bdt(e["revenue"]),
        cost_bdt=_bdt(e["cost"]), gross_profit_bdt=_bdt(e["revenue"] - e["cost"]),
        margin_pct=_pct(e["revenue"] - e["cost"], e["revenue"])) for e in products.values()),
        key=lambda r: (-r.gross_profit_bdt, r.sku))
    return ProfitSummary(
        start_date=start, end_date=end, revenue_bdt=_bdt(revenue),
        cost_of_goods_bdt=_bdt(cost), gross_profit_bdt=_bdt(gross),
        gross_margin_pct=_pct(gross, costed_revenue), expenses_bdt=_bdt(spent),
        net_profit_bdt=_bdt(gross - spent), lines_without_cost=uncosted,
        revenue_without_cost_bdt=_bdt(uncosted_revenue), products=rows,
    )


def _check_range(start: date, end: date) -> None:
    if end < start or (end - start).days > MAX_MONEY_DAYS:
        raise ValueError("Date range is invalid.")


_EXPENSES = text("""
    SELECT expense_date, category, amount_minor FROM expenses
    WHERE tenant_id = :t AND expense_date BETWEEN :start AND :end
""")


def _expenses(connection, params) -> list[ExpenseRow]:
    return [ExpenseRow(r["expense_date"], str(r["category"]), int(r["amount_minor"]))
            for r in connection.execute(_EXPENSES, params).mappings()]


def database_cash_flow_reader(engine: Engine) -> CashFlowReader:
    def read(authority: TenantAuthority, start: date, end: date) -> CashFlowSummary:
        require_permission(authority, MONEY_PERMISSION)
        _check_range(start, end)
        params = {"t": UUID(authority.tenant_id), "start": start, "end": end}
        try:
            with tenant_transaction(engine, authority) as connection:
                payments = [PaymentRow(r["paid_on"], str(r["method"]), int(r["amount_minor"]))
                            for r in connection.execute(text("""
                                SELECT paid_on, method, amount_minor FROM payments
                                WHERE tenant_id = :t AND paid_on BETWEEN :start AND :end
                            """), params).mappings()]
                expenses = _expenses(connection, params)
                # Still to collect at the end date: confirmed/delivered orders placed by then,
                # less the payments received for them by then. An order with no payment rows
                # at all (imported before payments existed) falls back to its recorded
                # amount received, so it is never shown as wholly unpaid.
                receivable = connection.execute(text("""
                    SELECT COALESCE(SUM(GREATEST(o.total_amount_minor - CASE
                        WHEN ever.order_id IS NULL THEN o.amount_received_minor
                        ELSE COALESCE(paid.amount, 0) END, 0)), 0)
                    FROM orders o
                    LEFT JOIN (
                        SELECT order_id, SUM(amount_minor) AS amount FROM payments
                        WHERE tenant_id = :t AND paid_on <= :end GROUP BY order_id
                    ) paid ON paid.order_id = o.id
                    LEFT JOIN (
                        SELECT DISTINCT order_id FROM payments WHERE tenant_id = :t
                    ) ever ON ever.order_id = o.id
                    WHERE o.tenant_id = :t AND o.status IN ('confirmed', 'delivered')
                      AND o.order_date <= :end
                """), params).scalar_one()
        except (SQLAlchemyError, ValueError) as error:
            raise MoneyUnavailable("Cash flow unavailable.") from error
        return summarize_cash_flow(start, end, payments, expenses, max(0, int(receivable)))

    return read


def database_profit_reader(engine: Engine) -> ProfitReader:
    def read(authority: TenantAuthority, start: date, end: date) -> ProfitSummary:
        require_permission(authority, MONEY_PERMISSION)
        _check_range(start, end)
        params = {"t": UUID(authority.tenant_id), "start": start, "end": end}
        try:
            with tenant_transaction(engine, authority) as connection:
                lines = [SoldLine(str(r["sku"]), str(r["product"]), int(r["quantity"]),
                                  int(r["line_total_minor"]),
                                  None if r["cost"] is None else int(r["cost"]))
                         for r in connection.execute(text("""
                             SELECT item.sku,
                                 item.product_name || ' ' || item.variant_name AS product,
                                 item.quantity, item.line_total_minor, v.cost_price_minor AS cost
                             FROM order_items item
                             JOIN orders o ON o.tenant_id = item.tenant_id AND o.id = item.order_id
                             LEFT JOIN product_variants v ON v.tenant_id = item.tenant_id
                                 AND (v.id = item.variant_id
                                      OR (item.variant_id IS NULL AND v.sku = item.sku))
                             WHERE item.tenant_id = :t AND o.status IN ('confirmed', 'delivered')
                               AND o.order_date BETWEEN :start AND :end
                             ORDER BY item.sku
                         """), params).mappings()]
                expenses = _expenses(connection, params)
        except (SQLAlchemyError, ValueError) as error:
            raise MoneyUnavailable("Profit unavailable.") from error
        return summarize_profit(start, end, lines, expenses)

    return read
