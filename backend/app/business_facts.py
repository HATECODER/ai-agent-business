"""Deterministic tenant-scoped facts for the November merchant demonstration."""

from collections.abc import Callable
from datetime import date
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
                        SELECT task_key, title, category, priority, status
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
