"""Quotation payload rules, the agent tool, the PDF and the HTTP contract."""

from datetime import date, datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from backend.app.actions import ProposalRejected, validate_payload
from backend.app.agents.tools import TOOLS
from backend.app.ai.runtime import build_context
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole
from backend.app.business_profile import BusinessProfile
from backend.app.main import create_app
from backend.app.quotation_pdf import quotation_pdf
from backend.app.quotations import (
    PublicQuotation,
    Quotation,
    QuotationRejected,
    QuoteRequest,
    ShareLink,
    build_payload,
    display_status,
    taka,
    with_discount,
)
from backend.app.quotations_api import QuotationServices
from backend.tests.test_protected_api import FakeVerifier, MutableResolver, headers
from scripts.agent_live_smoke import AUTHORITY, REF, fixture_services

CATALOG = {"S-1": {"sku": "S-1", "product_name": "Shirt", "variant_name": "Blue", "base_price_minor": 85050}}
PAYLOAD = build_payload(QuoteRequest(lead_key="LD-1", lines=[{"sku": " s-1", "quantity": 2}]), CATALOG, "Mina", REF)
TOKEN = "A" * 22


def test_payload_is_priced_by_the_server_and_must_add_up():
    assert PAYLOAD["total_minor"] == 170100 and PAYLOAD["discount_minor"] == 0
    assert PAYLOAD["valid_until"] == "2026-11-15"
    assert validate_payload("draft_quotation", PAYLOAD)["total_minor"] == 170100
    line = PAYLOAD["lines"][0]
    for change in ({"total_minor": 1}, {"subtotal_minor": 1}, {"discount_minor": 100}, {"lines": []},
                   {"lines": [line, line]}, {"lead_key": None}, {"note": "<b>"}, {"discount_minor": -1}):
        with pytest.raises(ProposalRejected):
            validate_payload("draft_quotation", {**PAYLOAD, **change})


def test_discount_stays_between_zero_and_the_subtotal():
    assert with_discount(PAYLOAD, 10_000)["total_minor"] == 160100
    validate_payload("draft_quotation", with_discount(PAYLOAD, PAYLOAD["subtotal_minor"]))
    for bad in (-1, PAYLOAD["subtotal_minor"] + 1):
        with pytest.raises(QuotationRejected):
            with_discount(PAYLOAD, bad)


def test_expiry_applies_only_while_the_customer_has_not_answered():
    day = date(2026, 11, 10)
    assert display_status("sent", day, day) == "sent"
    assert display_status("sent", day, date(2026, 11, 11)) == "expired"
    assert display_status("accepted", day, date(2026, 11, 11)) == "accepted"
    assert (taka(170100), taka(170150)) == ("1,701", "1,701.50")


def run_tool(**args):
    context = build_context(AUTHORITY, "quotation", REF, fixture_services([]))
    return context, TOOLS["propose_quotation"].handler(context, args).data


def test_agent_proposes_catalog_prices_and_never_a_discount():
    lines = [{"product": "leather belt", "quantity": 3}]
    context, data = run_tool(customer_key="CUST-001", lines=lines)
    assert data["total_bdt"] == "2,700" and context.proposals[0].payload["discount_minor"] == 0
    for extra in ({"discount": 100}, {"unit_price": 1}, {"discount_percent": 10}):
        context, data = run_tool(customer_key="CUST-001", lines=lines, **extra)
        assert "only the owner" in data["error"] and context.proposals == []
    assert "LD-NOPE" in run_tool(lead_key="LD-NOPE", lines=lines)[1]["error"]
    assert len(run_tool(customer_key="CUST-001", lines=[{"product": "t-shirt", "quantity": 1}])[1]["candidates"]) > 1
    for bad in ([], "x", ["x"], [{"product": "leather belt"}], [{"product": "leather belt", "quantity": 0}]):
        context, data = run_tool(customer_key="CUST-001", lines=bad)
        assert "error" in data and context.proposals == []
    assert run_tool(customer_key="CUST-001", lines=[{"product": "leather belt", "quantity": 9999}])[1]["low_stock_warning"]


def quote(**changes):
    return Quotation(**{
        "quote_key": "Q-2026-0001", "status": "approved", "customer_name": "মিনা <b>&amp;", "lead_key": "LD-1",
        "customer_key": None, "valid_until": "2026-11-15", "total_bdt": 1601, "phone_last4": "5678",
        "created_at": datetime(2026, 11, 1, tzinfo=timezone.utc), "subtotal_minor": 170100, "discount_minor": 10_000,
        "total_minor": 160100, "note": "", "sent_at": None, "accepted_at": None, "order_key": None,
        "lines": [{"sku": "S-1", "product": "নীল শার্ট", "quantity": 2, "unit_price_minor": 85050,
                   "line_total_minor": 170100}], **changes})


def test_pdf_embeds_a_bangla_font_and_handles_any_text():
    profile = BusinessProfile(shop_name="নকশি ফ্যাশন", contact_info="01700000000", delivery_info="ঢাকায় ৬০ টাকা")
    content = quotation_pdf(quote(), profile)
    assert content.startswith(b"%PDF-") and b"NotoSansBengali" in content
    assert quotation_pdf(quote(lines=quote().lines * 60), None).count(b"/Type /Page\n") >= 2


class FakeStore:
    def __init__(self):
        self.shared = []

    def list(self, _authority):
        return []

    def get(self, _authority, key):
        return quote() if key == "Q-2026-0001" else None

    def share(self, _authority, key, _correlation):
        self.shared.append(key)
        return ShareLink(quote_key=key, url="https://app.example/q/x", expires_at=None, customer_name="Mina",
                         total_minor=160100, valid_until="2026-11-15")

    def pending_payload(self, _authority, _proposal_id):
        return PAYLOAD


class FakeProposals:
    def __init__(self):
        self.rejected = []

    def propose(self, _authority, agent_id, action_type, payload, required=None):
        from backend.app.actions import Proposal
        now = datetime.now(timezone.utc)
        return Proposal(id=uuid4(), agent_id=agent_id, action_type=action_type,
                        payload=validate_payload(action_type, payload), status="pending", created_at=now, expires_at=now)

    def replace(self, authority, proposal_id, payload, required, _correlation):
        self.rejected.append(proposal_id)
        return self.propose(authority, "quotation", "draft_quotation", payload, required)


class NoProfile:
    def get(self, _authority):
        return None


def client(store=None, proposals=None):
    from backend.app.agents.tools import AgentServices
    public = PublicQuotation(shop_name="Shop", contact_info="", delivery_info="", quote_key="Q-2026-0001", status="sent",
                             valid_until="2026-11-15", note="", subtotal_minor=1, discount_minor=0, total_minor=1, lines=[])
    services = QuotationServices(store or FakeStore(), NoProfile(), lambda t: public if t == TOKEN else None,
                                 lambda t: "accepted" if t == TOKEN else "not_found")
    return TestClient(create_app(AuthServices(FakeVerifier(), MutableResolver(MerchantRole.OWNER)),
                                 agent_services=AgentServices(proposals=proposals or FakeProposals()),
                                 quotation_services=services))


def test_member_routes():
    api = client()
    assert api.get("/api/v1/quotations").status_code == 401
    assert api.get("/api/v1/quotations", headers=headers()).json() == {"quotations": []}
    assert api.get("/api/v1/quotations/Q-2026-0009", headers=headers()).status_code == 404
    assert api.get("/api/v1/quotations/nope", headers=headers()).status_code == 422
    pdf = api.get("/api/v1/quotations/Q-2026-0001/pdf", headers=headers())
    assert pdf.headers["content-type"] == "application/pdf" and "Q-2026-0001.pdf" in pdf.headers["content-disposition"]
    shared = api.post("/api/v1/quotations/Q-2026-0001/share", headers=headers()).json()
    assert "BDT 1,601" in shared["message"] and shared["whatsapp_url"].startswith("https://wa.me/?text=")


def test_a_discount_replaces_the_waiting_quotation():
    proposals, old = FakeProposals(), uuid4()
    api = client(proposals=proposals)
    path = f"/api/v1/quotations/proposals/{old}/discount"
    changed = api.post(path, headers=headers(), json={"discount_bdt": 101}).json()
    assert changed["payload"]["total_minor"] == 160000 and proposals.rejected == [old]
    assert api.post(path, headers=headers(), json={"discount_bdt": 1702}).status_code == 409
    assert api.post(path, headers=headers(), json={"discount_bdt": -1}).status_code == 422


def test_public_routes_need_a_real_token_and_are_limited():
    api = client()
    assert api.post("/api/v1/public/quotation", json={"token": TOKEN}).json()["quote_key"] == "Q-2026-0001"
    assert api.post("/api/v1/public/quotation", json={"token": "টোকেন"}).status_code == 404
    assert api.post("/api/v1/public/quotation/accept", json={"token": "B" * 22}).status_code == 404
    codes = [api.post("/api/v1/public/quotation/accept", json={"token": TOKEN}).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
