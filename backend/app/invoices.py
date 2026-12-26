"""Invoices built on demand from an order, its line items and its payments.

An invoice is a view, not a stored document: the numbers always match the
order. BizPilot never sends an invoice; the owner prints or copies it.
"""

from collections.abc import Callable
from datetime import date
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import (
    AuthorizationDenied,
    Permission,
    TenantAuthority,
    require_permission,
)
from backend.app.business_profile import BusinessProfile
from backend.app.database import tenant_transaction

INVOICE_PERMISSION = Permission.FINANCE_SUMMARY_READ


class InvoicesUnavailable(RuntimeError):
    """Invoice data could not be read."""


class InvoiceLine(BaseModel):
    line_no: int
    sku: str
    product: str
    quantity: int
    unit_price_bdt: int
    line_total_bdt: int


class InvoicePayment(BaseModel):
    payment_key: str
    paid_on: date
    method: str
    amount_bdt: int


class Invoice(BaseModel):
    invoice_number: str
    order_key: str
    order_date: date
    status: str
    customer_key: str
    customer_name: str | None
    lines: list[InvoiceLine]
    total_bdt: int
    received_bdt: int
    outstanding_bdt: int
    payments: list[InvoicePayment]


class InvoiceRow(BaseModel):
    invoice_number: str
    order_key: str
    order_date: date
    status: str
    customer_key: str
    total_bdt: int
    received_bdt: int
    outstanding_bdt: int


InvoiceReader = Callable[[TenantAuthority, str], Invoice | None]
InvoiceListReader = Callable[[TenantAuthority, date], list[InvoiceRow]]


def invoice_number(order_key: str) -> str:
    return f"INV-{order_key}"


def _may_see_names(authority: TenantAuthority) -> bool:
    try:
        require_permission(authority, Permission.CUSTOMER_DETAILS_READ)
    except AuthorizationDenied:
        return False
    return True


def database_invoice_reader(engine: Engine) -> InvoiceReader:
    def read(authority: TenantAuthority, order_key: str) -> Invoice | None:
        require_permission(authority, INVOICE_PERMISSION)
        params = {"t": UUID(authority.tenant_id), "k": order_key.strip().upper()}
        try:
            with tenant_transaction(engine, authority) as connection:
                order = connection.execute(text("""
                    SELECT o.id, o.order_key, o.order_date, o.status, o.total_amount_minor,
                        o.amount_received_minor, c.customer_key, c.display_name
                    FROM orders o
                    JOIN customers c ON c.tenant_id = o.tenant_id AND c.id = o.customer_id
                    WHERE o.tenant_id = :t AND upper(o.order_key) = :k
                """), params).mappings().one_or_none()
                if order is None:
                    return None
                ids = {"t": params["t"], "o": order["id"]}
                lines = connection.execute(text("""
                    SELECT line_no, sku, product_name || ' ' || variant_name AS product, quantity,
                        unit_price_minor, line_total_minor
                    FROM order_items WHERE tenant_id = :t AND order_id = :o ORDER BY line_no
                """), ids).mappings().all()
                payments = connection.execute(text("""
                    SELECT payment_key, paid_on, method, amount_minor FROM payments
                    WHERE tenant_id = :t AND order_id = :o ORDER BY paid_on, payment_key
                """), ids).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise InvoicesUnavailable("Invoice unavailable.") from error
        total, received = int(order["total_amount_minor"]), int(order["amount_received_minor"])
        return Invoice(
            invoice_number=invoice_number(order["order_key"]), order_key=order["order_key"],
            order_date=order["order_date"], status=order["status"],
            customer_key=order["customer_key"],
            customer_name=order["display_name"] if _may_see_names(authority) else None,
            lines=[InvoiceLine(line_no=r["line_no"], sku=r["sku"], product=r["product"],
                               quantity=r["quantity"], unit_price_bdt=r["unit_price_minor"] // 100,
                               line_total_bdt=r["line_total_minor"] // 100) for r in lines],
            total_bdt=total // 100, received_bdt=received // 100,
            outstanding_bdt=(total - received) // 100,
            payments=[InvoicePayment(payment_key=r["payment_key"], paid_on=r["paid_on"],
                                     method=r["method"], amount_bdt=r["amount_minor"] // 100)
                      for r in payments],
        )

    return read


def database_invoice_list_reader(engine: Engine) -> InvoiceListReader:
    def read(authority: TenantAuthority, reference_date: date) -> list[InvoiceRow]:
        require_permission(authority, INVOICE_PERMISSION)
        try:
            with tenant_transaction(engine, authority) as connection:
                rows = connection.execute(text("""
                    SELECT o.order_key, o.order_date, o.status, c.customer_key,
                        o.total_amount_minor, o.amount_received_minor
                    FROM orders o
                    JOIN customers c ON c.tenant_id = o.tenant_id AND c.id = o.customer_id
                    WHERE o.tenant_id = :t AND o.status IN ('confirmed', 'delivered')
                      AND o.order_date <= :ref
                    ORDER BY o.order_date DESC, o.order_key LIMIT 50
                """), {"t": UUID(authority.tenant_id), "ref": reference_date}).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise InvoicesUnavailable("Invoices unavailable.") from error
        return [InvoiceRow(
            invoice_number=invoice_number(r["order_key"]), order_key=r["order_key"],
            order_date=r["order_date"], status=r["status"], customer_key=r["customer_key"],
            total_bdt=r["total_amount_minor"] // 100, received_bdt=r["amount_received_minor"] // 100,
            outstanding_bdt=(r["total_amount_minor"] - r["amount_received_minor"]) // 100)
            for r in rows]

    return read


def invoice_as_text(invoice: Invoice, profile: BusinessProfile | None = None) -> str:
    """Plain text the owner can print, or paste into WhatsApp or email."""
    shop = profile.shop_name if profile else "Invoice"
    lines = [f"{shop} - Invoice {invoice.invoice_number}",
             f"Order {invoice.order_key} · {invoice.order_date.isoformat()}",
             f"Customer: {invoice.customer_name or invoice.customer_key}", ""]
    for line in invoice.lines:
        lines.append(f"{line.line_no}. {line.product} ({line.sku}) x {line.quantity} @ "
                     f"BDT {line.unit_price_bdt:,} = BDT {line.line_total_bdt:,}")
    if not invoice.lines:
        lines.append("(no line items recorded)")
    discount = sum(line.line_total_bdt for line in invoice.lines) - invoice.total_bdt
    if discount > 0:
        lines += ["", f"Discount: BDT {discount:,}"]
    lines += ["", f"Total: BDT {invoice.total_bdt:,}"]
    for payment in invoice.payments:
        lines.append(f"Paid {payment.paid_on.isoformat()} ({payment.method}): "
                     f"BDT {payment.amount_bdt:,}")
    lines.append(f"Amount due: BDT {invoice.outstanding_bdt:,}" if invoice.outstanding_bdt
                 else "Paid in full. Thank you!")
    if profile and profile.payment_methods and invoice.outstanding_bdt:
        lines.append(f"Pay by: {profile.payment_methods}")
    if profile and profile.contact_info:
        lines.append(profile.contact_info)
    return "\n".join(lines)
