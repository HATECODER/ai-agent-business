"""Suppliers, purchase costs and purchase-order drafts.

Costs and quantities come from SQL and server arithmetic only. A purchase-order
draft is a record to copy into a message or call; BizPilot never sends or pays it.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.database import tenant_transaction

# Purchase costs are commercial data: only roles that manage products may see them.
PROCUREMENT_PERMISSION = Permission.PRODUCTS_MANAGE


class ProcurementUnavailable(RuntimeError):
    """Supplier or purchase data could not be read."""


class PurchaseDraftNotFound(LookupError):
    """The purchase draft does not exist in this tenant."""


class SupplierProduct(BaseModel):
    sku: str
    product: str
    variant: str
    unit_cost_minor: int
    min_order_qty: int
    preferred: bool
    quantity: int
    low_stock_threshold: int


class Supplier(BaseModel):
    supplier_key: str
    name: str
    phone: str
    lead_time_days: int
    payment_terms: str
    products: list[SupplierProduct]


SupplierReader = Callable[[TenantAuthority], list[Supplier]]


def database_supplier_reader(engine: Engine) -> SupplierReader:
    def read(authority: TenantAuthority) -> list[Supplier]:
        require_permission(authority, PROCUREMENT_PERMISSION)
        try:
            with tenant_transaction(engine, authority) as connection:
                rows = connection.execute(
                    text("""
                        SELECT s.supplier_key, s.name, s.phone, s.lead_time_days, s.payment_terms,
                            v.sku, p.name AS product, v.name AS variant, sp.unit_cost_minor,
                            sp.min_order_qty, sp.preferred,
                            COALESCE(SUM(b.quantity), 0) AS quantity,
                            COALESCE(MIN(b.low_stock_threshold), 0) AS low_stock_threshold
                        FROM suppliers s
                        LEFT JOIN supplier_products sp
                            ON sp.tenant_id = s.tenant_id AND sp.supplier_id = s.id
                        LEFT JOIN product_variants v
                            ON v.tenant_id = sp.tenant_id AND v.id = sp.variant_id
                        LEFT JOIN products p ON p.tenant_id = v.tenant_id AND p.id = v.product_id
                        LEFT JOIN inventory_balances b
                            ON b.tenant_id = v.tenant_id AND b.variant_id = v.id
                        WHERE s.tenant_id = :t AND s.active
                        GROUP BY s.supplier_key, s.name, s.phone, s.lead_time_days,
                            s.payment_terms, v.sku, p.name, v.name, sp.unit_cost_minor,
                            sp.min_order_qty, sp.preferred
                        ORDER BY s.supplier_key, v.sku
                    """),
                    {"t": UUID(authority.tenant_id)},
                ).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise ProcurementUnavailable("Supplier data unavailable.") from error
        suppliers: dict[str, Supplier] = {}
        for row in rows:
            supplier = suppliers.setdefault(row["supplier_key"], Supplier(
                supplier_key=row["supplier_key"], name=row["name"], phone=row["phone"],
                lead_time_days=row["lead_time_days"], payment_terms=row["payment_terms"],
                products=[]))
            if row["sku"] is not None:
                supplier.products.append(SupplierProduct(
                    sku=row["sku"], product=row["product"], variant=row["variant"],
                    unit_cost_minor=row["unit_cost_minor"], min_order_qty=row["min_order_qty"],
                    preferred=row["preferred"], quantity=int(row["quantity"]),
                    low_stock_threshold=int(row["low_stock_threshold"])))
        return list(suppliers.values())

    return read


# ── restock plan (pure server arithmetic) ───────────────────────────────────

class PlanLine(BaseModel):
    sku: str
    product: str
    quantity_now: int
    suggested_units: int
    order_units: int
    unit_cost_minor: int
    line_total_minor: int


class SupplierPlan(BaseModel):
    supplier_key: str
    supplier: str
    lead_time_days: int
    lines: list[PlanLine]
    total_minor: int


def restock_plan(suppliers: list[Supplier]) -> tuple[list[SupplierPlan], list[str]]:
    """Low-stock variants grouped by preferred supplier.

    order_units = max(suggested restock, supplier minimum), where suggested =
    max(0, 2*threshold - quantity), the same rule the Inventory agent uses.
    Returns the plans and low-stock SKUs that have no preferred supplier.
    """
    preferred: dict[str, tuple[Supplier, SupplierProduct]] = {}
    low: dict[str, SupplierProduct] = {}
    for supplier in suppliers:
        for product in supplier.products:
            if product.quantity <= product.low_stock_threshold:
                low[product.sku] = product
                if product.preferred:
                    preferred[product.sku] = (supplier, product)
    plans: dict[str, SupplierPlan] = {}
    for sku in sorted(preferred):
        supplier, product = preferred[sku]
        suggested = max(0, 2 * product.low_stock_threshold - product.quantity)
        units = max(suggested, product.min_order_qty)
        line = PlanLine(sku=sku, product=f"{product.product} {product.variant}".strip(),
                        quantity_now=product.quantity, suggested_units=suggested,
                        order_units=units, unit_cost_minor=product.unit_cost_minor,
                        line_total_minor=units * product.unit_cost_minor)
        plan = plans.setdefault(supplier.supplier_key, SupplierPlan(
            supplier_key=supplier.supplier_key, supplier=supplier.name,
            lead_time_days=supplier.lead_time_days, lines=[], total_minor=0))
        plan.lines.append(line)
        plan.total_minor += line.line_total_minor
    return list(plans.values()), sorted(set(low) - set(preferred))


# ── purchase-order drafts ───────────────────────────────────────────────────

class PurchaseDraftLine(BaseModel):
    line_no: int
    sku: str
    product_name: str
    quantity: int
    unit_cost_minor: int
    line_total_minor: int


class PurchaseDraft(BaseModel):
    id: UUID
    po_key: str
    supplier_key: str
    supplier: str
    supplier_phone: str
    status: str
    note: str
    total_minor: int
    created_at: datetime
    lines: list[PurchaseDraftLine]


class PurchaseDraftStore(Protocol):
    def list(self, authority: TenantAuthority, include_archived: bool) -> list[PurchaseDraft]: ...

    def archive(self, authority: TenantAuthority, draft_id: UUID) -> PurchaseDraft: ...


@dataclass
class DatabasePurchaseDraftStore:
    engine: Engine

    def _load(self, connection, authority: TenantAuthority, where: str, params: dict):
        heads = connection.execute(
            text(
                "SELECT d.id, d.po_key, s.supplier_key, s.name AS supplier, "
                "s.phone AS supplier_phone, d.status, d.note, d.total_minor, d.created_at "
                "FROM purchase_order_drafts d JOIN suppliers s "
                "ON s.tenant_id = d.tenant_id AND s.id = d.supplier_id "
                "WHERE d.tenant_id = :t AND " + where  # nosec B608 - fixed clauses only
                + " ORDER BY d.created_at DESC LIMIT 50"
            ),
            {"t": UUID(authority.tenant_id), **params},
        ).mappings().all()
        if not heads:
            return []
        lines = connection.execute(
            text("SELECT po_id, line_no, sku, product_name, quantity, unit_cost_minor, "
                 "line_total_minor FROM purchase_order_draft_lines "
                 "WHERE tenant_id = :t AND po_id = ANY(:ids) ORDER BY po_id, line_no"),
            {"t": UUID(authority.tenant_id), "ids": [h["id"] for h in heads]},
        ).mappings().all()
        by_po: dict[UUID, list[PurchaseDraftLine]] = {}
        for line in lines:
            by_po.setdefault(line["po_id"], []).append(
                PurchaseDraftLine.model_validate({k: v for k, v in line.items() if k != "po_id"}))
        return [PurchaseDraft(**dict(h), lines=by_po.get(h["id"], [])) for h in heads]

    def list(self, authority: TenantAuthority, include_archived: bool) -> list[PurchaseDraft]:
        require_permission(authority, PROCUREMENT_PERMISSION)
        where = "TRUE" if include_archived else "d.status = 'draft'"
        try:
            with tenant_transaction(self.engine, authority) as connection:
                return self._load(connection, authority, where, {})
        except SQLAlchemyError as error:
            raise ProcurementUnavailable("Purchase drafts unavailable.") from error

    def archive(self, authority: TenantAuthority, draft_id: UUID) -> PurchaseDraft:
        require_permission(authority, PROCUREMENT_PERMISSION)
        try:
            with tenant_transaction(self.engine, authority) as connection:
                updated = connection.execute(
                    text("UPDATE purchase_order_drafts SET status = 'archived' "
                         "WHERE tenant_id = :t AND id = :id RETURNING id"),
                    {"t": UUID(authority.tenant_id), "id": draft_id},
                ).first()
                if updated is None:
                    raise PurchaseDraftNotFound("Purchase draft not found.")
                return self._load(connection, authority, "d.id = :id", {"id": draft_id})[0]
        except SQLAlchemyError as error:
            raise ProcurementUnavailable("Purchase drafts unavailable.") from error


def draft_as_text(draft: PurchaseDraft, shop_name: str | None = None) -> str:
    """Plain text the owner can paste into WhatsApp or email to the supplier."""
    lines = [f"Purchase order {draft.po_key}" + (f" from {shop_name}" if shop_name else ""),
             f"To: {draft.supplier}", ""]
    for line in draft.lines:
        lines.append(f"{line.line_no}. {line.product_name} ({line.sku}) x {line.quantity} @ "
                     f"BDT {line.unit_cost_minor // 100:,} = BDT {line.line_total_minor // 100:,}")
    lines += ["", f"Total: BDT {draft.total_minor // 100:,}"]
    if draft.note:
        lines.append(f"Note: {draft.note}")
    return "\n".join(lines)
