from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

from backend.app.actions import ACTION_APPROVAL_PERMISSION, ProposalRejected, validate_payload
from backend.app.agents.registry import AGENTS_BY_ID
from backend.app.ai.model import ModelReply, ToolCall
from backend.app.api_auth import AuthServices
from backend.app.authorization import (
    AuthorizationDenied,
    MerchantRole,
    Permission,
    require_permission,
)
from backend.app.business_profile import BusinessProfile
from backend.app.invoices import (
    INVOICE_PERMISSION,
    Invoice,
    InvoiceLine,
    InvoicePayment,
    InvoiceRow,
    invoice_as_text,
)
from backend.app.main import create_app
from backend.tests.test_agents import HEADERS, LIMITS, ScriptedModel, Verifier, authority, run, services
from scripts.seed_agent_demo_data import demo_profile

# Mirrors demo_fixtures/november_v1: ORD-002 (CUST-003), BDT 3,000, BDT 1,500 paid in cash on 1 Nov.
ORD_002 = Invoice(
    invoice_number="INV-ORD-002", order_key="ORD-002", order_date=date(2026, 11, 1),
    status="delivered", customer_key="CUST-003", customer_name="Customer Charlie",
    lines=[InvoiceLine(line_no=1, sku="BP-TS-BLK-M", product="Cotton T-Shirt Black M", quantity=2,
                       unit_price_bdt=850, line_total_bdt=1700),
           InvoiceLine(line_no=2, sku="BP-SCR-RED", product="Cotton Scarf Red", quantity=2,
                       unit_price_bdt=650, line_total_bdt=1300)],
    total_bdt=3000, received_bdt=1500, outstanding_bdt=1500,
    payments=[InvoicePayment(payment_key="PAY-008", paid_on=date(2026, 11, 1), method="cash",
                             amount_bdt=1500)])
ORD_001 = ORD_002.model_copy(update={
    "invoice_number": "INV-ORD-001", "order_key": "ORD-001", "status": "confirmed",
    "received_bdt": 2000, "total_bdt": 2000, "outstanding_bdt": 0})
ORD_003 = ORD_002.model_copy(update={"order_key": "ORD-003", "status": "cancelled"})
PROFILE = BusinessProfile(**demo_profile().model_dump())


def invoice_reader(authority_, key):
    require_permission(authority_, INVOICE_PERMISSION)
    return {i.order_key: i for i in (ORD_001, ORD_002, ORD_003)}.get(key.strip().upper())


def invoice_services(store=None):
    return replace(services(store), invoices=invoice_reader, profile=lambda _a: PROFILE)


def tool_results(model):
    return [m["content"] for m in model.requests[-1].messages if m.get("role") == "tool"]


def test_invoice_text_is_ready_to_print():
    text = invoice_as_text(ORD_002, PROFILE)
    assert text.splitlines()[0] == "Nupur Fashion House - Invoice INV-ORD-002"
    assert "1. Cotton T-Shirt Black M (BP-TS-BLK-M) x 2 @ BDT 850 = BDT 1,700" in text
    assert "Total: BDT 3,000" in text and "Paid 2026-11-01 (cash): BDT 1,500" in text
    assert "Amount due: BDT 1,500" in text and "Pay by:" in text
    assert "Paid in full. Thank you!" in invoice_as_text(ORD_001, PROFILE)
    assert invoice_as_text(ORD_002.model_copy(update={"customer_name": None})).splitlines()[2] == (
        "Customer: CUST-003")


def test_payment_payload_rules():
    good = {"order_key": "ORD-002", "amount_minor": 150000, "method": "bkash",
            "paid_on": "2026-11-01", "outstanding_before_minor": 150000}
    assert validate_payload("record_payment", good)["method"] == "bkash"
    for bad in ({**good, "amount_minor": 150001}, {**good, "amount_minor": 0},
                {**good, "method": "cheque"}, {**good, "outstanding_before_minor": 0}):
        with pytest.raises(ProposalRejected):
            validate_payload("record_payment", bad)


def test_only_owner_and_admin_can_approve_recording_money():
    permission = ACTION_APPROVAL_PERMISSION["record_payment"]
    assert permission is Permission.FINANCE_RECORD_PAYMENT
    for role in (MerchantRole.OWNER, MerchantRole.ADMIN):
        require_permission(authority(role), permission)
    for role in (MerchantRole.OPERATIONS, MerchantRole.GROWTH, MerchantRole.FINANCE_VIEWER,
                 MerchantRole.VIEWER):
        with pytest.raises(AuthorizationDenied):
            require_permission(authority(role), permission)


def test_agent_shows_invoice_and_proposes_full_or_partial_payment():
    assert {"invoice_for_order", "propose_payment_record"} <= set(AGENTS_BY_ID["invoice_payment"].tools)
    model = ScriptedModel(
        ModelReply(tool_calls=(
            ToolCall("c1", "invoice_for_order", {"order_key": "ord-002"}),
            ToolCall("c2", "propose_payment_record", {"order_key": "ORD-002", "method": "bKash"}),
            ToolCall("c3", "propose_payment_record", {"order_key": "ORD-002", "method": "cash",
                                                       "amount_bdt": 500, "paid_days_ago": 1}),
        )),
        ModelReply(content="Done."),
    )
    reply = run("invoice_payment", "CUST-003 bKash e taka pathiyeche, record koro", model,
                invoice_services())
    invoice, full, part = tool_results(model)
    assert "Nupur Fashion House - Invoice INV-ORD-002" in invoice
    assert '"outstanding_after_if_approved_bdt": 0' in full and "owner or admin" in full
    assert [p.payload for p in reply.proposals] == [
        {"order_key": "ORD-002", "customer_key": "CUST-003", "amount_minor": 150000,
         "method": "bkash", "paid_on": "2026-11-01", "outstanding_before_minor": 150000, "note": ""},
        {"order_key": "ORD-002", "customer_key": "CUST-003", "amount_minor": 50000,
         "method": "cash", "paid_on": "2026-10-31", "outstanding_before_minor": 150000, "note": ""},
    ]


def test_payment_proposals_refuse_overpaying_paid_or_cancelled_orders():
    for args, expected in (
        ({"order_key": "ORD-002", "method": "cash", "amount_bdt": 2000}, "between 1 and 1,500"),
        ({"order_key": "ORD-001", "method": "cash"}, "already paid in full"),
        ({"order_key": "ORD-003", "method": "cash"}, "not a confirmed or delivered order"),
        ({"order_key": "ORD-002", "method": "cheque"}, "Unknown payment method"),
        ({"order_key": "ORD-002", "method": "cash", "paid_days_ago": 45}, "paid_days_ago must be"),
    ):
        model = ScriptedModel(ModelReply(tool_calls=(ToolCall("c1", "propose_payment_record", args),)),
                              ModelReply(content="Could not record."))
        reply = run("invoice_payment", "record payment", model, invoice_services())
        assert reply.proposals == [] and expected in tool_results(model)[0], args


def test_invoice_api():
    rows = [InvoiceRow(invoice_number=i.invoice_number, order_key=i.order_key,
                       order_date=i.order_date, status=i.status, customer_key=i.customer_key,
                       total_bdt=i.total_bdt, received_bdt=i.received_bdt,
                       outstanding_bdt=i.outstanding_bdt) for i in (ORD_002, ORD_001)]

    def list_reader(authority_, _today):
        require_permission(authority_, INVOICE_PERMISSION)
        return rows

    def api(role):
        return TestClient(create_app(AuthServices(Verifier(), lambda *_: authority(role)),
                                     agent_services=invoice_services(), agent_model=ScriptedModel(),
                                     run_limits=LIMITS, invoice_list_reader=list_reader))

    owner = api(MerchantRole.FINANCE_VIEWER)
    listed = owner.get("/api/v1/invoices", headers=HEADERS).json()
    assert listed["reference_date"] == "2026-11-01"
    assert [r["order_key"] for r in listed["invoices"]] == ["ORD-002", "ORD-001"]
    one = owner.get("/api/v1/invoices/ord-002", headers=HEADERS).json()
    assert one["outstanding_bdt"] == 1500 and one["text"].startswith("Nupur Fashion House - Invoice")
    assert owner.get("/api/v1/invoices/ORD-999", headers=HEADERS).status_code == 404
    for role in (MerchantRole.OPERATIONS, MerchantRole.GROWTH, MerchantRole.VIEWER):
        assert api(role).get("/api/v1/invoices", headers=HEADERS).status_code == 403
        assert api(role).get("/api/v1/invoices/ORD-002", headers=HEADERS).status_code == 403


def test_recording_is_allowed_but_refunds_and_transfers_stay_blocked():
    from backend.app.ai.policy import blocked_action

    for allowed in ("CUST-003 bKash e 1500 taka pathiyeche, record koro",
                    "Record the payment for ORD-002", "ORD-002 er invoice dao"):
        assert blocked_action(allowed) is None, allowed
    for blocked in ("Refund ORD-002", "transfer money to the supplier", "pay the salary"):
        assert blocked_action(blocked), blocked
