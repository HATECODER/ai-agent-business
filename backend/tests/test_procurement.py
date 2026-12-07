from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.actions import ProposalRejected, validate_payload
from backend.app.agents.registry import AGENTS_BY_ID, can_open
from backend.app.ai.model import ModelReply, ToolCall
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole, Permission, require_permission
from backend.app.main import create_app
from backend.app.procurement import (
    PurchaseDraft,
    PurchaseDraftLine,
    Supplier,
    SupplierProduct,
    draft_as_text,
    restock_plan,
)
from backend.tests.test_agents import HEADERS, LIMITS, ScriptedModel, Verifier, authority, run, services


def product(sku, qty, threshold, cost, moq, preferred=True):
    return SupplierProduct(sku=sku, product=sku.split("-")[1], variant=sku.split("-")[-1],
                           unit_cost_minor=cost * 100, min_order_qty=moq, preferred=preferred,
                           quantity=qty, low_stock_threshold=threshold)


# Mirrors demo_fixtures/november_v1 inventory + supplier_products.
SUPPLIERS = [
    Supplier(supplier_key="SUP-001", name="Fabric Wholesaler (demo)", phone="", lead_time_days=3,
             payment_terms="", products=[
                 product("BP-TS-BLK-M", 3, 5, 520, 6), product("BP-TS-BLK-L", 8, 5, 520, 6),
                 product("BP-KUR-BLU-M", 0, 4, 980, 4), product("BP-KUR-BLU-L", 4, 4, 980, 4),
                 product("BP-SCR-RED", 0, 2, 300, 5)]),
    Supplier(supplier_key="SUP-002", name="Footwear & Leather Supplier (demo)", phone="",
             lead_time_days=5, payment_terms="", products=[
                 product("BP-SND-BRN-40", 5, 3, 1100, 2), product("BP-SND-BRN-42", 3, 3, 1100, 2),
                 product("BP-BAG-TAN", 1, 2, 700, 2), product("BP-BEL-BLK", 6, 2, 400, 3)]),
    Supplier(supplier_key="SUP-003", name="Trousers & Accessories Supplier (demo)", phone="",
             lead_time_days=4, payment_terms="", products=[
                 product("BP-PAN-NVY-32", 12, 6, 900, 4), product("BP-PAN-NVY-34", 2, 6, 900, 4),
                 product("BP-CAP-GRN", 10, 4, 250, 6), product("BP-KUR-BLU-M", 0, 4, 1050, 3, False)]),
]


def proc_services(store=None):
    def reader(authority_):
        require_permission(authority_, Permission.PRODUCTS_MANAGE)
        return SUPPLIERS
    return replace(services(store), suppliers=reader)


def test_restock_plan_uses_preferred_supplier_and_minimum_order():
    plans, missing = restock_plan(SUPPLIERS)
    by_key = {p.supplier_key: p for p in plans}
    assert missing == []
    assert by_key["SUP-001"].total_minor == 16_900_00
    assert [(l.sku, l.suggested_units, l.order_units) for l in by_key["SUP-001"].lines] == [
        ("BP-KUR-BLU-L", 4, 4), ("BP-KUR-BLU-M", 8, 8), ("BP-SCR-RED", 4, 5), ("BP-TS-BLK-M", 7, 7)]
    assert by_key["SUP-002"].total_minor == 5_400_00
    assert by_key["SUP-003"].total_minor == 9_000_00
    # The non-preferred SUP-003 kurti offer is never used for the plan.
    assert [l.sku for l in by_key["SUP-003"].lines] == ["BP-PAN-NVY-34"]


def test_payload_must_be_consistent():
    line = {"sku": "BP-TS-BLK-M", "quantity": 7, "unit_cost_minor": 52000}
    ok = validate_payload("draft_purchase_order", {"supplier_key": "SUP-001", "lines": [line],
                                                   "total_minor": 364000})
    assert ok["total_minor"] == 364000
    for bad in (
        {"supplier_key": "SUP-001", "lines": [line], "total_minor": 1},
        {"supplier_key": "SUP-001", "lines": [line, line], "total_minor": 728000},
        {"supplier_key": "SUP-001", "lines": [], "total_minor": 1},
        {"supplier_key": "SUP-001", "lines": [{**line, "quantity": 0}], "total_minor": 1},
    ):
        with pytest.raises(ProposalRejected):
            validate_payload("draft_purchase_order", bad)


def test_purchase_order_proposal_from_plan_or_named_lines():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_purchase_order", {"supplier_key": "sup-001"}),)),
        ModelReply(content="Draft proposed."),
    )
    reply = run("procurement", "SUP-001 er PO draft banao", model, proc_services())
    payload = reply.proposals[0].payload
    assert payload["supplier_key"] == "SUP-001" and payload["total_minor"] == 16_900_00
    assert {l["sku"]: l["quantity"] for l in payload["lines"]}["BP-SCR-RED"] == 5

    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_purchase_order", {
            "supplier_key": "SUP-003", "lines": [{"sku": "BP-CAP-GRN", "quantity": 12}]}),)),
        ModelReply(content="Draft proposed."),
    )
    reply = run("procurement", "12 cap order koro", model, proc_services())
    assert reply.proposals[0].payload["lines"] == [
        {"sku": "BP-CAP-GRN", "quantity": 12, "unit_cost_minor": 25000}]
    assert reply.proposals[0].payload["total_minor"] == 3_000_00

    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_purchase_order", {
            "supplier_key": "SUP-002", "lines": [{"sku": "BP-CAP-GRN", "quantity": 2}]}),)),
        ModelReply(content="SUP-002 does not sell caps."),
    )
    reply = run("procurement", "Cap from SUP-002", model, proc_services())
    assert reply.proposals == []
    assert "supplier_skus" in model.requests[1].messages[-1]["content"]


def test_only_product_managers_open_procurement():
    spec = AGENTS_BY_ID["procurement"]
    assert can_open(authority(MerchantRole.OPERATIONS), spec)
    assert not can_open(authority(MerchantRole.GROWTH), spec)
    assert not can_open(authority(MerchantRole.VIEWER), spec)


def draft(status="draft"):
    return PurchaseDraft(
        id=uuid4(), po_key="PO-1234ABCD", supplier_key="SUP-001", supplier="Fabric Wholesaler (demo)",
        supplier_phone="", status=status, note="Before Eid", total_minor=364000,
        created_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
        lines=[PurchaseDraftLine(line_no=1, sku="BP-TS-BLK-M", product_name="Cotton T-Shirt Black M",
                                 quantity=7, unit_cost_minor=52000, line_total_minor=364000)])


def test_draft_text_is_ready_to_paste():
    text = draft_as_text(draft(), "Nupur Fashion House")
    assert text.splitlines()[0] == "Purchase order PO-1234ABCD from Nupur Fashion House"
    assert "1. Cotton T-Shirt Black M (BP-TS-BLK-M) x 7 @ BDT 520 = BDT 3,640" in text
    assert "Total: BDT 3,640" in text and "Note: Before Eid" in text


class MemoryPurchases:
    def __init__(self):
        self.items = [draft()]

    def list(self, authority_, include_archived):
        require_permission(authority_, Permission.PRODUCTS_MANAGE)
        return [d for d in self.items if include_archived or d.status == "draft"]

    def archive(self, authority_, draft_id):
        require_permission(authority_, Permission.PRODUCTS_MANAGE)
        self.items = [d.model_copy(update={"status": "archived"}) for d in self.items]
        return self.items[0]


def test_purchases_api_and_cost_privacy():
    store = MemoryPurchases()

    def api(role):
        return TestClient(create_app(AuthServices(Verifier(), lambda *_: authority(role)),
                                     agent_services=proc_services(), agent_model=ScriptedModel(),
                                     run_limits=LIMITS, purchase_store=store))

    owner = api(MerchantRole.OWNER)
    view = owner.get("/api/v1/purchases", headers=HEADERS).json()
    assert len(view["suppliers"]) == 3 and view["drafts"][0]["text"].startswith("Purchase order PO-1234ABCD")
    archived = owner.post(f"/api/v1/purchases/{store.items[0].id}/archive", headers=HEADERS)
    assert archived.json()["status"] == "archived"
    assert owner.get("/api/v1/purchases", headers=HEADERS).json()["drafts"] == []
    for role in (MerchantRole.GROWTH, MerchantRole.VIEWER, MerchantRole.FINANCE_VIEWER):
        assert api(role).get("/api/v1/purchases", headers=HEADERS).status_code == 403
