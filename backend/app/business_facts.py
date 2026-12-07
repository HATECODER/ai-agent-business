"""Deterministic tenant-scoped facts for the November merchant demonstration."""

from collections.abc import Callable
from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.database import tenant_transaction


class BusinessFactsUnavailable(RuntimeError):
    """Business facts could not be read without exposing infrastructure details."""


class FinanceSummary(BaseModel):
    reference_date: date
    order_count: int = Field(ge=0)
    revenue_bdt: int = Field(ge=0)
    receipts_bdt: int = Field(ge=0)
    receivable_bdt: int = Field(ge=0)
    average_order_value_bdt: float = Field(ge=0)
    expenses_bdt: int = Field(ge=0)
    receipts_less_expenses_bdt: int


class InactiveCustomerSummary(BaseModel):
    reference_date: date
    inactive_days: int = Field(ge=1, le=365)
    inactive_customer_keys: list[str]


class AttentionTask(BaseModel):
    task_key: str
    title: str
    category: str
    priority: str
    status: str
    assignee: str | None = None
    due_date: date | None = None


class AttentionTaskSummary(BaseModel):
    tasks: list[AttentionTask]


FinanceReader = Callable[[TenantAuthority, date], FinanceSummary]
InactiveCustomerReader = Callable[[TenantAuthority, date, int], InactiveCustomerSummary]
TaskReader = Callable[[TenantAuthority], AttentionTaskSummary]


def database_finance_reader(engine: Engine) -> FinanceReader:
    def read(authority: TenantAuthority, reference_date: date) -> FinanceSummary:
        require_permission(authority, Permission.FINANCE_SUMMARY_READ)
        try:
            with tenant_transaction(engine, authority) as connection:
                row = connection.execute(
                    text("""
                        WITH sales AS (
                            SELECT COUNT(*) AS order_count,
                                   COALESCE(SUM(total_amount_minor), 0) AS revenue,
                                   COALESCE(SUM(amount_received_minor), 0) AS receipts
                            FROM orders
                            WHERE tenant_id = :tenant_id AND order_date = :reference_date
                              AND status IN ('confirmed', 'delivered')
                        ), dated_expenses AS (
                            SELECT COALESCE(SUM(amount_minor), 0) AS expenses
                            FROM expenses
                            WHERE tenant_id = :tenant_id AND expense_date = :reference_date
                        )
                        SELECT order_count, revenue, receipts, expenses FROM sales, dated_expenses
                    """),
                    {"tenant_id": UUID(authority.tenant_id), "reference_date": reference_date},
                ).mappings().one()
        except (SQLAlchemyError, ValueError) as error:
            raise BusinessFactsUnavailable("Finance summary unavailable.") from error
        revenue = int(row["revenue"]) // 100
        receipts = int(row["receipts"]) // 100
        expenses = int(row["expenses"]) // 100
        count = int(row["order_count"])
        return FinanceSummary(
            reference_date=reference_date,
            order_count=count,
            revenue_bdt=revenue,
            receipts_bdt=receipts,
            receivable_bdt=revenue - receipts,
            average_order_value_bdt=round(revenue / count, 2) if count else 0,
            expenses_bdt=expenses,
            receipts_less_expenses_bdt=receipts - expenses,
        )

    return read


def database_inactive_customer_reader(engine: Engine) -> InactiveCustomerReader:
    def read(
        authority: TenantAuthority, reference_date: date, inactive_days: int
    ) -> InactiveCustomerSummary:
        require_permission(authority, Permission.CUSTOMER_SEGMENTS_READ)
        if not 1 <= inactive_days <= 365:
            raise ValueError("Inactive window is invalid.")
        try:
            with tenant_transaction(engine, authority) as connection:
                rows = connection.execute(
                    text("""
                        SELECT customer.customer_key
                        FROM customers AS customer
                        LEFT JOIN orders AS customer_order
                          ON customer_order.tenant_id = customer.tenant_id
                         AND customer_order.customer_id = customer.id
                         AND customer_order.status = 'delivered'
                        WHERE customer.tenant_id = :tenant_id
                        GROUP BY customer.id, customer.customer_key
                        HAVING MAX(customer_order.order_date) IS NULL
                           OR MAX(customer_order.order_date) <
                              :reference_date - CAST(:inactive_days AS integer)
                        ORDER BY customer.customer_key
                    """),
                    {
                        "tenant_id": UUID(authority.tenant_id),
                        "reference_date": reference_date,
                        "inactive_days": inactive_days,
                    },
                ).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise BusinessFactsUnavailable("Customer segment unavailable.") from error
        return InactiveCustomerSummary(
            reference_date=reference_date,
            inactive_days=inactive_days,
            inactive_customer_keys=[str(row["customer_key"]) for row in rows],
        )

    return read


def database_attention_task_reader(engine: Engine) -> TaskReader:
    def read(authority: TenantAuthority) -> AttentionTaskSummary:
        require_permission(authority, Permission.TASKS_READ)
        try:
            with tenant_transaction(engine, authority) as connection:
                rows = connection.execute(
                    text("""
                        SELECT task_key, title, category, priority, status, assignee, due_date
                        FROM tasks
                        WHERE tenant_id = :tenant_id
                          AND status IN ('pending', 'in_progress')
                        ORDER BY CASE priority
                            WHEN 'critical' THEN 0 WHEN 'high' THEN 1
                            WHEN 'medium' THEN 2 ELSE 3 END, task_key
                    """),
                    {"tenant_id": UUID(authority.tenant_id)},
                ).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise BusinessFactsUnavailable("Task summary unavailable.") from error
        return AttentionTaskSummary(tasks=[AttentionTask.model_validate(dict(row)) for row in rows])

    return read


class PeriodSummary(BaseModel):
    """Order-cohort sales, receipts and dated expenses for an inclusive date range."""

    start_date: date
    end_date: date
    order_count: int = Field(ge=0)
    revenue_bdt: int = Field(ge=0)
    receipts_bdt: int = Field(ge=0)
    receivable_bdt: int = Field(ge=0)
    expenses_bdt: int = Field(ge=0)
    receipts_less_expenses_bdt: int
    expenses_by_category: dict[str, int] = Field(default_factory=dict)


class UnpaidOrder(BaseModel):
    order_key: str
    customer_key: str
    order_date: date
    status: str
    total_bdt: int
    received_bdt: int
    outstanding_bdt: int
    days_outstanding: int


class UnpaidOrderSummary(BaseModel):
    reference_date: date
    orders: list[UnpaidOrder]
    total_outstanding_bdt: int


class CustomerEvent(BaseModel):
    occurred_on: date
    kind: str
    channel: str
    summary: str


class CustomerTimeline(BaseModel):
    customer_key: str
    display_name: str
    order_count: int
    delivered_or_confirmed_count: int
    lifetime_revenue_bdt: int
    last_order_date: date | None
    interaction_count: int
    complaint_count: int
    events: list[CustomerEvent]


PeriodReader = Callable[[TenantAuthority, date, date], PeriodSummary]
UnpaidOrderReader = Callable[[TenantAuthority, date], UnpaidOrderSummary]
CustomerTimelineReader = Callable[[TenantAuthority, str], CustomerTimeline | None]

MAX_PERIOD_DAYS = 366


def database_period_reader(engine: Engine) -> PeriodReader:
    def read(authority: TenantAuthority, start: date, end: date) -> PeriodSummary:
        require_permission(authority, Permission.FINANCE_SUMMARY_READ)
        if end < start or (end - start).days > MAX_PERIOD_DAYS:
            raise ValueError("Date range is invalid.")
        params = {"tenant_id": UUID(authority.tenant_id), "start": start, "end": end}
        try:
            with tenant_transaction(engine, authority) as connection:
                sales = connection.execute(
                    text("""
                        SELECT COUNT(*) AS order_count,
                               COALESCE(SUM(total_amount_minor), 0) AS revenue,
                               COALESCE(SUM(amount_received_minor), 0) AS receipts
                        FROM orders
                        WHERE tenant_id = :tenant_id
                          AND order_date BETWEEN :start AND :end
                          AND status IN ('confirmed', 'delivered')
                    """),
                    params,
                ).mappings().one()
                categories = connection.execute(
                    text("""
                        SELECT category, COALESCE(SUM(amount_minor), 0) AS amount
                        FROM expenses
                        WHERE tenant_id = :tenant_id
                          AND expense_date BETWEEN :start AND :end
                        GROUP BY category ORDER BY category
                    """),
                    params,
                ).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise BusinessFactsUnavailable("Period summary unavailable.") from error
        revenue = int(sales["revenue"]) // 100
        receipts = int(sales["receipts"]) // 100
        by_category = {str(row["category"]): int(row["amount"]) // 100 for row in categories}
        expenses = sum(by_category.values())
        return PeriodSummary(
            start_date=start,
            end_date=end,
            order_count=int(sales["order_count"]),
            revenue_bdt=revenue,
            receipts_bdt=receipts,
            receivable_bdt=revenue - receipts,
            expenses_bdt=expenses,
            receipts_less_expenses_bdt=receipts - expenses,
            expenses_by_category=by_category,
        )

    return read


def database_unpaid_order_reader(engine: Engine) -> UnpaidOrderReader:
    def read(authority: TenantAuthority, reference_date: date) -> UnpaidOrderSummary:
        require_permission(authority, Permission.FINANCE_SUMMARY_READ)
        try:
            with tenant_transaction(engine, authority) as connection:
                rows = connection.execute(
                    text("""
                        SELECT o.order_key, c.customer_key, o.order_date, o.status,
                               o.total_amount_minor, o.amount_received_minor
                        FROM orders AS o
                        JOIN customers AS c
                          ON c.tenant_id = o.tenant_id AND c.id = o.customer_id
                        WHERE o.tenant_id = :tenant_id
                          AND o.status IN ('confirmed', 'delivered')
                          AND o.amount_received_minor < o.total_amount_minor
                          AND o.order_date <= :reference_date
                        ORDER BY o.order_date, o.order_key
                        LIMIT 100
                    """),
                    {"tenant_id": UUID(authority.tenant_id), "reference_date": reference_date},
                ).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise BusinessFactsUnavailable("Unpaid orders unavailable.") from error
        orders = [
            UnpaidOrder(
                order_key=str(row["order_key"]),
                customer_key=str(row["customer_key"]),
                order_date=row["order_date"],
                status=str(row["status"]),
                total_bdt=int(row["total_amount_minor"]) // 100,
                received_bdt=int(row["amount_received_minor"]) // 100,
                outstanding_bdt=(int(row["total_amount_minor"]) - int(row["amount_received_minor"])) // 100,
                days_outstanding=(reference_date - row["order_date"]).days,
            )
            for row in rows
        ]
        return UnpaidOrderSummary(
            reference_date=reference_date,
            orders=orders,
            total_outstanding_bdt=sum(order.outstanding_bdt for order in orders),
        )

    return read


def database_customer_timeline_reader(engine: Engine) -> CustomerTimelineReader:
    """Business Memory: one customer's orders and recorded interactions, newest first."""

    def read(authority: TenantAuthority, customer_key: str) -> CustomerTimeline | None:
        require_permission(authority, Permission.CUSTOMER_DETAILS_READ)
        key = customer_key.strip()
        if not key or len(key) > 120:
            raise ValueError("Customer key is invalid.")
        params = {"tenant_id": UUID(authority.tenant_id), "customer_key": key}
        try:
            with tenant_transaction(engine, authority) as connection:
                customer = connection.execute(
                    text("""
                        SELECT id, customer_key, display_name FROM customers
                        WHERE tenant_id = :tenant_id AND customer_key = :customer_key
                    """),
                    params,
                ).mappings().one_or_none()
                if customer is None:
                    return None
                params["customer_id"] = customer["id"]
                orders = connection.execute(
                    text("""
                        SELECT order_key, order_date, status, total_amount_minor
                        FROM orders
                        WHERE tenant_id = :tenant_id AND customer_id = :customer_id
                        ORDER BY order_date DESC, order_key LIMIT 50
                    """),
                    params,
                ).mappings().all()
                interactions = connection.execute(
                    text("""
                        SELECT occurred_at::date AS occurred_on, kind, channel, summary
                        FROM customer_interactions
                        WHERE tenant_id = :tenant_id AND customer_id = :customer_id
                        ORDER BY occurred_at DESC LIMIT 50
                    """),
                    params,
                ).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise BusinessFactsUnavailable("Customer timeline unavailable.") from error
        counted = [o for o in orders if o["status"] in ("confirmed", "delivered")]
        events = [
            CustomerEvent(
                occurred_on=o["order_date"],
                kind=f"order_{o['status']}",
                channel="order",
                summary=f"{o['order_key']}: BDT {int(o['total_amount_minor']) // 100:,}",
            )
            for o in orders
        ] + [
            CustomerEvent(
                occurred_on=i["occurred_on"], kind=str(i["kind"]),
                channel=str(i["channel"]), summary=str(i["summary"]),
            )
            for i in interactions
        ]
        events.sort(key=lambda event: event.occurred_on, reverse=True)
        return CustomerTimeline(
            customer_key=str(customer["customer_key"]),
            display_name=str(customer["display_name"]),
            order_count=len(orders),
            delivered_or_confirmed_count=len(counted),
            lifetime_revenue_bdt=sum(int(o["total_amount_minor"]) for o in counted) // 100,
            last_order_date=orders[0]["order_date"] if orders else None,
            interaction_count=len(interactions),
            complaint_count=sum(1 for i in interactions if i["kind"] == "complaint"),
            events=events[:30],
        )

    return read


class ProductSalesRow(BaseModel):
    sku: str
    product: str
    variant: str
    units_sold: int
    order_count: int
    revenue_bdt: int | None  # hidden for roles without finance or segment access
    current_stock: int | None


class SlowMover(BaseModel):
    sku: str
    product: str
    variant: str
    current_stock: int


class ProductSalesSummary(BaseModel):
    start_date: date
    end_date: date
    best_sellers: list[ProductSalesRow]
    slow_movers: list[SlowMover]


class CustomerValue(BaseModel):
    customer_key: str
    order_count: int
    revenue_bdt: int
    last_order_date: date
    skus: list[str]
    products: list[str]


class CustomerValueSummary(BaseModel):
    start_date: date
    end_date: date
    customers: list[CustomerValue]


ProductSalesReader = Callable[[TenantAuthority, date, date], ProductSalesSummary]
CustomerValueReader = Callable[[TenantAuthority, date, date], CustomerValueSummary]


def _may_see_revenue(authority: TenantAuthority) -> bool:
    from backend.app.authorization import AuthorizationDenied

    for permission in (Permission.FINANCE_SUMMARY_READ, Permission.CUSTOMER_SEGMENTS_READ):
        try:
            require_permission(authority, permission)
            return True
        except AuthorizationDenied:
            continue
    return False


def database_product_sales_reader(engine: Engine) -> ProductSalesReader:
    """Units and revenue per variant from confirmed/delivered order lines, plus slow movers."""

    def read(authority: TenantAuthority, start: date, end: date) -> ProductSalesSummary:
        require_permission(authority, Permission.PRODUCTS_READ)
        if end < start or (end - start).days > MAX_PERIOD_DAYS:
            raise ValueError("Date range is invalid.")
        params = {"tenant_id": UUID(authority.tenant_id), "start": start, "end": end}
        try:
            with tenant_transaction(engine, authority) as connection:
                sold = connection.execute(
                    text("""
                        WITH stock AS (
                            SELECT variant.sku, SUM(balance.quantity) AS quantity
                            FROM inventory_balances AS balance
                            JOIN product_variants AS variant
                              ON variant.tenant_id = balance.tenant_id AND variant.id = balance.variant_id
                            WHERE balance.tenant_id = :tenant_id
                            GROUP BY variant.sku
                        )
                        SELECT item.sku, MIN(item.product_name) AS product,
                               MIN(item.variant_name) AS variant,
                               SUM(item.quantity) AS units, COUNT(DISTINCT item.order_id) AS orders,
                               SUM(item.line_total_minor) AS revenue, MIN(stock.quantity) AS stock
                        FROM order_items AS item
                        JOIN orders AS o ON o.tenant_id = item.tenant_id AND o.id = item.order_id
                        LEFT JOIN stock ON stock.sku = item.sku
                        WHERE item.tenant_id = :tenant_id
                          AND o.status IN ('confirmed', 'delivered')
                          AND o.order_date BETWEEN :start AND :end
                        GROUP BY item.sku
                        ORDER BY units DESC, revenue DESC, item.sku
                        LIMIT 25
                    """),
                    params,
                ).mappings().all()
                slow = connection.execute(
                    text("""
                        SELECT variant.sku, product.name AS product, variant.name AS variant,
                               SUM(balance.quantity) AS stock
                        FROM inventory_balances AS balance
                        JOIN product_variants AS variant
                          ON variant.tenant_id = balance.tenant_id AND variant.id = balance.variant_id
                        JOIN products AS product
                          ON product.tenant_id = variant.tenant_id AND product.id = variant.product_id
                        WHERE balance.tenant_id = :tenant_id AND product.active AND variant.active
                          AND NOT EXISTS (
                              SELECT 1 FROM order_items AS item
                              JOIN orders AS o ON o.tenant_id = item.tenant_id AND o.id = item.order_id
                              WHERE item.tenant_id = :tenant_id AND item.sku = variant.sku
                                AND o.status IN ('confirmed', 'delivered')
                                AND o.order_date BETWEEN :start AND :end
                          )
                        GROUP BY variant.sku, product.name, variant.name
                        HAVING SUM(balance.quantity) > 0
                        ORDER BY SUM(balance.quantity) DESC, variant.sku
                        LIMIT 25
                    """),
                    params,
                ).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise BusinessFactsUnavailable("Product sales unavailable.") from error
        show_revenue = _may_see_revenue(authority)
        return ProductSalesSummary(
            start_date=start,
            end_date=end,
            best_sellers=[
                ProductSalesRow(
                    sku=str(r["sku"]), product=str(r["product"]), variant=str(r["variant"]),
                    units_sold=int(r["units"]), order_count=int(r["orders"]),
                    revenue_bdt=int(r["revenue"]) // 100 if show_revenue else None,
                    current_stock=int(r["stock"]) if r["stock"] is not None else None,
                )
                for r in sold
            ],
            slow_movers=[
                SlowMover(sku=str(r["sku"]), product=str(r["product"]), variant=str(r["variant"]),
                          current_stock=int(r["stock"]))
                for r in slow
            ],
        )

    return read


def database_customer_value_reader(engine: Engine) -> CustomerValueReader:
    """Customers ranked by confirmed/delivered revenue, with what they bought (keys only)."""

    def read(authority: TenantAuthority, start: date, end: date) -> CustomerValueSummary:
        require_permission(authority, Permission.CUSTOMER_SEGMENTS_READ)
        if end < start or (end - start).days > MAX_PERIOD_DAYS:
            raise ValueError("Date range is invalid.")
        try:
            with tenant_transaction(engine, authority) as connection:
                rows = connection.execute(
                    text("""
                        SELECT c.customer_key, COUNT(DISTINCT o.id) AS orders,
                               SUM(o.total_amount_minor) AS revenue, MAX(o.order_date) AS last_order,
                               ARRAY(SELECT DISTINCT item.sku FROM order_items AS item
                                     JOIN orders AS o2 ON o2.tenant_id = item.tenant_id AND o2.id = item.order_id
                                     WHERE item.tenant_id = :tenant_id AND o2.customer_id = c.id
                                       AND o2.status IN ('confirmed', 'delivered')
                                       AND o2.order_date BETWEEN :start AND :end
                                     ORDER BY item.sku) AS skus,
                               ARRAY(SELECT DISTINCT item.product_name FROM order_items AS item
                                     JOIN orders AS o2 ON o2.tenant_id = item.tenant_id AND o2.id = item.order_id
                                     WHERE item.tenant_id = :tenant_id AND o2.customer_id = c.id
                                       AND o2.status IN ('confirmed', 'delivered')
                                       AND o2.order_date BETWEEN :start AND :end
                                     ORDER BY item.product_name) AS products
                        FROM customers AS c
                        JOIN orders AS o ON o.tenant_id = c.tenant_id AND o.customer_id = c.id
                        WHERE c.tenant_id = :tenant_id
                          AND o.status IN ('confirmed', 'delivered')
                          AND o.order_date BETWEEN :start AND :end
                        GROUP BY c.id, c.customer_key
                        ORDER BY revenue DESC, c.customer_key
                        LIMIT 50
                    """),
                    {"tenant_id": UUID(authority.tenant_id), "start": start, "end": end},
                ).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise BusinessFactsUnavailable("Customer segments unavailable.") from error
        return CustomerValueSummary(
            start_date=start,
            end_date=end,
            customers=[
                CustomerValue(
                    customer_key=str(r["customer_key"]), order_count=int(r["orders"]),
                    revenue_bdt=int(r["revenue"]) // 100, last_order_date=r["last_order"],
                    skus=list(r["skus"]), products=list(r["products"]),
                )
                for r in rows
            ],
        )

    return read


class StockMovement(BaseModel):
    occurred_at: datetime
    sku: str
    location: str
    quantity_before: int
    quantity_change: int
    quantity_after: int
    reason: str
    via_agent: bool


StockHistoryReader = Callable[[TenantAuthority, str, int], list[StockMovement]]


def database_stock_history_reader(engine: Engine) -> StockHistoryReader:
    """Recent recorded stock movements for one SKU, newest first."""

    def read(authority: TenantAuthority, sku: str, limit: int) -> list[StockMovement]:
        require_permission(authority, Permission.INVENTORY_READ)
        try:
            with tenant_transaction(engine, authority) as connection:
                rows = connection.execute(
                    text("""
                        SELECT m.occurred_at, v.sku, l.name AS location,
                            m.quantity_before, m.quantity_delta AS quantity_change,
                            m.quantity_after, m.reason,
                            COALESCE(m.source_reference = 'bizpilot-agent', false) AS via_agent
                        FROM inventory_movements m
                        JOIN product_variants v ON v.tenant_id = m.tenant_id AND v.id = m.variant_id
                        JOIN locations l ON l.tenant_id = m.tenant_id AND l.id = m.location_id
                        WHERE m.tenant_id = :t AND upper(v.sku) = upper(:sku)
                        ORDER BY m.occurred_at DESC, m.id
                        LIMIT :limit
                    """),
                    {"t": UUID(authority.tenant_id), "sku": sku, "limit": max(1, min(limit, 20))},
                ).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise BusinessFactsUnavailable("Stock history unavailable.") from error
        return [StockMovement.model_validate(dict(row)) for row in rows]

    return read
