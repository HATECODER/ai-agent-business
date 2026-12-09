"""Invoice pay page without a database: settings rules, tokens, routes and limits."""

from datetime import date, datetime, timezone
from urllib.parse import unquote
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.actions import Proposal, validate_payload
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole, Permission, require_permission
from backend.app.main import create_app
from backend.app.pay_api import PayServices, SlidingWindowLimiter
from backend.app.pay_links import (
    TOKEN_PATTERN,
    ClaimResult,
    PayLink,
    PaymentSettings,
    PaymentSettingsInput,
    PayRejected,
    PublicInvoice,
    new_token,
    pay_url,
    token_hash,
    whatsapp_url,
)
from backend.tests.test_inventory_import import Verifier, auth_headers, authority

TOKEN = "A" * 21 + "b"


def test_settings_accept_bangladeshi_mobile_numbers_only():
    settings = PaymentSettingsInput(bkash_number="+880 1712-345678", nagad_number="01812345678",
                                    pay_note="  Use your  invoice number  ")
    assert (settings.bkash_number, settings.pay_note) == ("01712345678", "Use your invoice number")
    assert PaymentSettingsInput(bkash_number="").bkash_number is None
    for bad in ("12345", "0171234567", "02712345678", "01212345678"):
        with pytest.raises(ValidationError):
            PaymentSettingsInput(bkash_number=bad)


def test_tokens_are_random_url_safe_and_only_their_hash_is_kept():
    tokens = {new_token() for _ in range(50)}
    assert len(tokens) == 50 and all(TOKEN_PATTERN.fullmatch(t) for t in tokens)
    digest = token_hash(TOKEN)
    assert len(digest) == 64 and TOKEN not in digest
    assert pay_url(TOKEN, "https://shop.example") == f"https://shop.example/pay/{TOKEN}"


def test_whatsapp_link_carries_the_whole_message_encoded():
    message = "Assalamu alaikum! Due: BDT 1,500 & more\nটাকা https://x.example/pay/abc?d=1"
    url = whatsapp_url(message)
    assert url.startswith("https://wa.me/?text=") and " " not in url and "\n" not in url
    assert unquote(url.removeprefix("https://wa.me/?text=")) == message


def test_limiter_blocks_after_the_limit_and_recovers():
    now = [0.0]
    limiter = SlidingWindowLimiter(2, 60, clock=lambda: now[0])
    assert limiter.allow("k") and limiter.allow("k") and not limiter.allow("k")
    assert limiter.allow("other")
    now[0] = 61
    assert limiter.allow("k")


def test_draft_and_payment_payloads_keep_optional_links_only_when_set():
    draft = {"kind": "message", "title": "Reminder", "body": "Pay here: [pay link] . Thanks!"}
    assert "pay_link_order_key" not in validate_payload("save_draft", draft)
    assert validate_payload("save_draft", {**draft, "pay_link_order_key": "ORD-002"})["pay_link_order_key"] == "ORD-002"
    payment = {"order_key": "ORD-002", "amount_minor": 100, "method": "bkash", "paid_on": "2026-11-01",
               "outstanding_before_minor": 100}
    assert "claim_id" not in validate_payload("record_payment", payment)
    claim = str(uuid4())
    assert validate_payload("record_payment", {**payment, "claim_id": claim})["claim_id"] == claim


INVOICE = PublicInvoice(
    shop_name="Nupur Fashion House", contact_info="", invoice_number="INV-ORD-002",
    order_date=date(2026, 10, 30), total_bdt=3000, received_bdt=1500, outstanding_bdt=1500,
    expires_at=datetime(2026, 12, 1, tzinfo=timezone.utc), lines=[], bkash_number="01712345678",
    bkash_type="payment", nagad_number=None, cod_enabled=True, pay_note="", pending_claim=False)


class FakeSettings:
    def get(self, a):
        require_permission(a, Permission.FINANCE_SUMMARY_READ)
        return PaymentSettings()

    def save(self, a, settings, _c):
        require_permission(a, Permission.FINANCE_RECORD_PAYMENT)
        return PaymentSettings(**settings.model_dump())


class FakeClaims:
    def __init__(self):
        self.payload_calls = []

    def list_pending(self, a):
        require_permission(a, Permission.FINANCE_SUMMARY_READ)
        return []

    def payment_payload(self, a, claim_id, today):
        require_permission(a, Permission.FINANCE_RECORD_PAYMENT)
        self.payload_calls.append(claim_id)
        if str(claim_id).startswith("0"):
            raise PayRejected("Cash on delivery is not a payment yet.")
        return {"order_key": "ORD-002", "amount_minor": 150000, "method": "bkash",
                "paid_on": today.isoformat(), "outstanding_before_minor": 150000,
                "note": "Customer reported TrxID AB12CD34EF", "claim_id": str(claim_id)}

    def dismiss(self, a, claim_id, _c):
        require_permission(a, Permission.FINANCE_RECORD_PAYMENT)


class FakeProposals:
    def __init__(self):
        self.calls = []

    def propose(self, a, agent_id, action_type, payload, required=Permission.COPILOT_USE):
        require_permission(a, required)
        self.calls.append((agent_id, action_type, required))
        now = datetime.now(timezone.utc)
        return Proposal(id=uuid4(), agent_id=agent_id, action_type=action_type,
                        payload=validate_payload(action_type, payload), status="pending",
                        created_at=now, expires_at=now)


def _create_link(a, order_key, _c):
    require_permission(a, Permission.FINANCE_RECORD_PAYMENT)
    return PayLink(order_key="ORD-002", url=f"https://shop.example/pay/{TOKEN}",
                   expires_at=datetime(2026, 12, 1, tzinfo=timezone.utc), outstanding_bdt=1500)


def client(role=MerchantRole.OWNER, claims=None, proposals=None, claim_status="received"):
    services = PayServices(FakeSettings(), _create_link,
                           lambda token: INVOICE if token == TOKEN else None,
                           lambda body: ClaimResult(status=claim_status, message="ok"),
                           claims or FakeClaims())
    return TestClient(create_app(AuthServices(Verifier(), lambda *_: authority(role)),
                                 proposal_store=proposals or FakeProposals(), pay_services=services))


def test_public_invoice_needs_no_login_and_hides_unknown_links():
    api = client()
    response = api.post("/api/v1/public/pay/invoice", json={"token": TOKEN})
    assert response.status_code == 200 and response.json()["outstanding_bdt"] == 1500
    assert "customer" not in response.text.lower()
    assert api.post("/api/v1/public/pay/invoice", json={"token": "B" * 22}).status_code == 404


def test_public_invoice_reads_are_rate_limited_per_link():
    api = client()
    codes = [api.post("/api/v1/public/pay/invoice", json={"token": TOKEN}).status_code for _ in range(31)]
    assert codes[:30] == [200] * 30 and codes[30] == 429


def test_public_claim_validates_input_and_limits_reports():
    api = client()
    assert api.post("/api/v1/public/pay/claim", json={"token": TOKEN, "method": "card"}).status_code == 422
    body = {"token": TOKEN, "method": "bkash", "trx_id": "AB12CD34EF", "sender_last3": "678"}
    codes = [api.post("/api/v1/public/pay/claim", json=body).status_code for _ in range(6)]
    assert codes[:5] == [200] * 5 and codes[5] == 429


def test_pay_link_and_settings_changes_are_owner_admin_only():
    finance = client(MerchantRole.FINANCE_VIEWER)
    assert finance.post("/api/v1/invoices/ORD-002/pay-link", headers=auth_headers()).status_code == 403
    assert finance.put("/api/v1/payment-settings", headers=auth_headers(),
                       json={"bkash_number": "01712345678"}).status_code == 403
    assert finance.get("/api/v1/payment-settings", headers=auth_headers()).status_code == 200

    response = client().post("/api/v1/invoices/ORD-002/pay-link", headers=auth_headers())
    assert response.status_code == 200
    body = response.json()
    assert body["url"] in body["message"] and body["whatsapp_url"].startswith("https://wa.me/?text=")
    saved = client().put("/api/v1/payment-settings", headers=auth_headers(),
                         json={"bkash_number": "01712 345678", "cod_enabled": True})
    assert saved.status_code == 200 and saved.json()["bkash_number"] == "01712345678"
    assert client().put("/api/v1/payment-settings", headers=auth_headers(),
                        json={"bkash_number": "999"}).status_code == 422


def test_a_claim_becomes_a_record_payment_card_never_a_payment():
    proposals = FakeProposals()
    claim_id = "1" + str(uuid4())[1:]
    response = client(proposals=proposals).post(f"/api/v1/payment-claims/{claim_id}/propose", headers=auth_headers())
    assert response.status_code == 200
    body = response.json()
    assert (body["action_type"], body["status"], body["payload"]["claim_id"]) == ("record_payment", "pending", claim_id)
    assert proposals.calls == [("invoice_payment", "record_payment", Permission.FINANCE_RECORD_PAYMENT)]
    cod = "0" + str(uuid4())[1:]
    refused = client().post(f"/api/v1/payment-claims/{cod}/propose", headers=auth_headers())
    assert refused.status_code == 409 and "Cash on delivery" in refused.json()["detail"]
    assert client(MerchantRole.OPERATIONS).post(
        f"/api/v1/payment-claims/{claim_id}/dismiss", headers=auth_headers()).status_code == 403
