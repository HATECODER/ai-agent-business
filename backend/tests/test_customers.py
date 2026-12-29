"""Customer accounts without a database: inputs, guards and the customer routes."""

from datetime import datetime, timezone
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app import customer_api
from backend.app.api_auth import AuthServices
from backend.app.authorization import AuthorizationDenied, MerchantRole
from backend.app.customer_api import CustomerServices
from backend.app.customers import (
    CustomerChats,
    CustomerDirectory,
    CustomerInviteInput,
    CustomerRejected,
    CustomerShop,
    CustomerShopView,
    DatabaseCustomerInvites,
    LinkResult,
    PortalAccess,
    PortalLink,
    customer_invite_url,
)
from backend.app.identity import VerifiedIdentity
from backend.app.main import create_app
from backend.app.pay_api import SlidingWindowLimiter
from backend.app.pay_links import ClaimResult
from backend.app.quotations import PublicQuotation
from backend.app.widget import MessageList, session_hash
from backend.app.workspaces import EmailNotVerified
from backend.tests.test_agents import HEADERS, authority
from backend.tests.test_agents import Verifier as AgentVerifier
from backend.tests.test_inventory_import import Verifier


def test_an_invite_names_exactly_one_customer_or_lead():
    assert CustomerInviteInput(customer_key=" cust-001 ").customer_key == "CUST-001"
    assert CustomerInviteInput(lead_key="ld-0001", email=" Buyer@Example.COM ").email == "buyer@example.com"
    assert CustomerInviteInput(customer_key="CUST-001", email="  ").email is None
    for bad in ({}, {"customer_key": "CUST-001", "lead_key": "LD-0001"}, {"customer_key": "   "},
                {"customer_key": "CUST 001"}, {"customer_key": "../x"}, {"customer_key": "CUST-001", "email": "nope"},
                {"customer_key": "C" * 41}):
        with pytest.raises(ValidationError):
            CustomerInviteInput(**bad)


def test_invite_links_go_to_the_customer_area():
    assert customer_invite_url("abc", "https://app.example") == "https://app.example/my/join/abc"


def test_malformed_links_never_reach_the_database():
    class NoDatabase:
        def begin(self):
            raise AssertionError("the database must not be called")

    now = datetime.now(timezone.utc)
    who = VerifiedIdentity("https://identity.example", "someone", now, now)
    directory = CustomerDirectory(NoDatabase())  # type: ignore[arg-type]
    for kind, token in (("pay", "short"), ("pay", "x" * 23), ("quote", "bad token with spaces"),
                        ("other", "A" * 22), ("invite", "")):
        assert directory.link(who, "a@b.example", kind, token).outcome == "not_found"  # type: ignore[arg-type]


# --- Routes (no database): a verified login, never a workspace authority ---------------


SHOP = UUID("10000000-0000-0000-0000-000000000001")
BEARER = {"Authorization": "Bearer test-token"}


class FakeDirectory:
    def __init__(self, outcome="linked"):
        self.outcome, self.calls = outcome, []

    def shops(self, identity):
        self.calls.append(("shops", identity.subject))
        return [CustomerShop(shop_id=SHOP, shop_name="Nupur", linked_at=datetime.now(timezone.utc))]

    def view(self, identity, shop_id):
        self.calls.append(("view", shop_id))
        if shop_id != SHOP:
            return None
        return CustomerShopView(shop_name="Nupur", contact_info="", full_history=False, quotations=[], orders=[])

    def link(self, identity, email, kind, token):
        self.calls.append(("link", email, kind, token))
        return LinkResult(outcome=self.outcome, shop_id=SHOP if self.outcome in ("linked", "already") else None,
                          shop_name="Nupur")


def _client(directory, verified_email=lambda _token: "buyer@example.com"):
    def no_membership(_identity, _tenant):
        raise AssertionError("customer routes must never resolve a workspace membership")

    auth = AuthServices(Verifier(), no_membership)
    return TestClient(create_app(auth, customer_services=CustomerServices(directory, verified_email)))


def test_customer_routes_need_a_login_but_no_workspace(monkeypatch):
    monkeypatch.setattr(customer_api, "_LINK_LIMIT", SlidingWindowLimiter(20, 3600))
    directory = FakeDirectory()
    client = _client(directory)
    assert client.get("/api/v1/my/shops").status_code == 401
    shops = client.get("/api/v1/my/shops", headers=BEARER)
    assert shops.status_code == 200 and shops.json()["shops"][0]["shop_name"] == "Nupur"
    assert client.get(f"/api/v1/my/shops/{SHOP}", headers=BEARER).status_code == 200
    missing = client.get("/api/v1/my/shops/20000000-0000-0000-0000-000000000001", headers=BEARER)
    assert missing.status_code == 404 and missing.json()["detail"] == "This shop is not in your account."
    assert client.get("/api/v1/my/shops/not-a-uuid", headers=BEARER).status_code == 422


def test_linking_uses_the_verified_email_and_explains_every_outcome(monkeypatch):
    monkeypatch.setattr(customer_api, "_LINK_LIMIT", SlidingWindowLimiter(50, 3600))
    body = {"kind": "invite", "token": "A" * 22}
    directory = FakeDirectory()
    saved = _client(directory).post("/api/v1/my/links", headers=BEARER, json=body)
    assert saved.status_code == 200 and saved.json() == {
        "shop_id": str(SHOP), "shop_name": "Nupur", "added": True, "message": "Saved to your account."}
    assert directory.calls[-1] == ("link", "buyer@example.com", "invite", "A" * 22)
    for outcome, status in (("already", 200), ("not_found", 404), ("used", 410), ("expired", 410),
                            ("wrong_email", 403), ("denied", 403)):
        response = _client(FakeDirectory(outcome)).post("/api/v1/my/links", headers=BEARER, json=body)
        assert response.status_code == status, outcome
    for bad in ({"kind": "staff", "token": "A" * 22}, {"kind": "pay"}, {"kind": "pay", "token": "x" * 65}):
        assert _client(FakeDirectory()).post("/api/v1/my/links", headers=BEARER, json=bad).status_code == 422

    def unverified(_token):
        raise EmailNotVerified("Verify your email address first.")

    blocked = FakeDirectory()
    assert _client(blocked, unverified).post("/api/v1/my/links", headers=BEARER, json=body).status_code == 403
    assert blocked.calls == []


def test_link_attempts_are_limited_per_login(monkeypatch):
    monkeypatch.setattr(customer_api, "_LINK_LIMIT", SlidingWindowLimiter(2, 3600))
    client = _client(FakeDirectory("not_found"))
    statuses = [client.post("/api/v1/my/links", headers=BEARER, json={"kind": "pay", "token": "A" * 22}).status_code
                for _ in range(3)]
    assert statuses == [404, 404, 429]


# --- The shop's side: invite, see and revoke portal access ------------------------------


class FakeInvites(DatabaseCustomerInvites):
    """The real permission checks, with the database work replaced."""

    def __init__(self):
        super().__init__(engine=None)  # type: ignore[arg-type]
        self.calls = []

    def _run(self, authority, work):
        self.calls.append(work.__qualname__.split(".")[-3])
        if self.calls[-1] == "access":
            return PortalAccess(links=[PortalLink(id=SHOP, linked_via="quote_link", scope="quotation",
                                                  document_key="QT-0001", created_at=datetime.now(timezone.utc))],
                                invitations=[])
        if self.calls[-1] == "revoke_link":
            raise CustomerRejected("That access was already removed. Nothing was changed.")
        return None


def _shop_client(invites, role=MerchantRole.OWNER):
    services = CustomerServices(FakeDirectory(), lambda _token: "owner@example.com", invites)
    return TestClient(create_app(AuthServices(AgentVerifier(), lambda *_: authority(role)), customer_services=services))


def test_portal_access_is_listed_for_members_who_read_leads():
    invites = FakeInvites()
    client = _shop_client(invites)
    found = client.get("/api/v1/customer-portal?customer_key=cust-001", headers=HEADERS)
    assert found.status_code == 200 and found.json()["links"][0]["document_key"] == "QT-0001"
    assert invites.calls == ["access"]
    for query in ("", "?customer_key=CUST-001&lead_key=LD-0001", "?customer_key=../x"):
        assert client.get(f"/api/v1/customer-portal{query}", headers=HEADERS).status_code == 422, query
    assert invites.calls == ["access"]
    assert _shop_client(invites).get("/api/v1/customer-portal?lead_key=LD-1").status_code == 401


def test_only_members_who_manage_leads_invite_or_revoke():
    invites = FakeInvites()
    viewer = _shop_client(invites, MerchantRole.VIEWER)
    assert viewer.post("/api/v1/customer-portal/invitations", headers=HEADERS,
                       json={"customer_key": "CUST-001"}).status_code == 403
    assert viewer.post(f"/api/v1/customer-portal/links/{SHOP}/revoke", headers=HEADERS).status_code == 403
    assert invites.calls == []
    owner = _shop_client(invites)
    assert owner.post(f"/api/v1/customer-portal/invitations/{SHOP}/revoke", headers=HEADERS).status_code == 204
    gone = owner.post(f"/api/v1/customer-portal/links/{SHOP}/revoke", headers=HEADERS)
    assert gone.status_code == 409 and "already removed" in gone.json()["detail"]
    assert owner.post("/api/v1/customer-portal/invitations", headers=HEADERS,
                      json={"customer_key": "CUST-001", "lead_key": "LD-0001"}).status_code == 422


def test_a_customer_login_cannot_use_the_shop_side():
    def no_membership(_identity, _tenant):
        raise AuthorizationDenied("not a member")

    services = CustomerServices(FakeDirectory(), lambda _token: "buyer@example.com", FakeInvites())
    client = TestClient(create_app(AuthServices(AgentVerifier(), no_membership), customer_services=services))
    assert client.get("/api/v1/customer-portal?customer_key=CUST-001", headers=HEADERS).status_code in (401, 403)
    assert client.post("/api/v1/customer-portal/invitations", headers=HEADERS,
                       json={"customer_key": "CUST-001"}).status_code in (401, 403)


# --- One document from the customer area --------------------------------------------


class DocumentDirectory(FakeDirectory):
    def quotation(self, identity, shop_id, quote_key):
        self.calls.append(("quotation", shop_id, quote_key))
        if quote_key != "QT-0001":
            return None
        return PublicQuotation(shop_name="Nupur", contact_info="", delivery_info="", quote_key="QT-0001",
                               status="sent", valid_until="2027-01-10", note="", subtotal_minor=100000,
                               discount_minor=0, total_minor=100000, lines=[])

    def accept_quotation(self, identity, shop_id, quote_key):
        self.calls.append(("accept", quote_key))
        return "accepted" if quote_key == "QT-0001" else "not_found"

    def invoice(self, identity, shop_id, order_key):
        return None

    def claim(self, identity, shop_id, order_key, method, trx_id, sender_last3):
        self.calls.append(("claim", order_key, method, trx_id, sender_last3))
        return ClaimResult(status="received", message="Thank you.")


def test_a_customer_opens_accepts_and_reports_only_through_their_login(monkeypatch):
    for name in ("_OPEN_LIMIT", "_ACT_LIMIT"):
        monkeypatch.setattr(customer_api, name, SlidingWindowLimiter(50, 3600))
    directory = DocumentDirectory()
    client = _client(directory)
    base = f"/api/v1/my/shops/{SHOP}"
    assert client.get(f"{base}/quotations/QT-0001").status_code == 401
    assert client.get(f"{base}/quotations/QT-0001", headers=BEARER).json()["quote_key"] == "QT-0001"
    assert client.get(f"{base}/quotations/QT-9999", headers=BEARER).status_code == 404
    assert client.get(f"{base}/quotations/..%2Fx", headers=BEARER).status_code in (404, 422)
    accepted = client.post(f"{base}/quotations/QT-0001/accept", headers=BEARER)
    assert accepted.status_code == 200 and accepted.json()["status"] == "accepted"
    assert client.post(f"{base}/quotations/QT-9999/accept", headers=BEARER).status_code == 404
    assert client.get(f"{base}/invoices/ORD-1", headers=BEARER).status_code == 404
    reported = client.post(f"{base}/invoices/ORD-1/claim", headers=BEARER,
                           json={"method": "bkash", "trx_id": "ABC12345", "sender_last3": "123"})
    assert reported.status_code == 200 and directory.calls[-1] == ("claim", "ORD-1", "bkash", "ABC12345", "123")
    assert client.post(f"{base}/invoices/ORD-1/claim", headers=BEARER, json={"method": "card"}).status_code == 422


def test_accepting_and_reporting_are_limited_per_login(monkeypatch):
    monkeypatch.setattr(customer_api, "_ACT_LIMIT", SlidingWindowLimiter(1, 3600))
    client = _client(DocumentDirectory())
    first = client.post(f"/api/v1/my/shops/{SHOP}/quotations/QT-0001/accept", headers=BEARER)
    second = client.post(f"/api/v1/my/shops/{SHOP}/quotations/QT-0001/accept", headers=BEARER)
    assert (first.status_code, second.status_code) == (200, 429)


# --- Chat from the customer area ------------------------------------------------------


class ChatDirectory(FakeDirectory):
    def __init__(self, start="started", owns=True):
        super().__init__()
        self.start_status, self.owns = start, owns

    def chat_start(self, identity, shop_id):
        self.calls.append(("chat_start", shop_id))
        return self.start_status, "T" * 22 if self.start_status == "started" else ""

    def chat_owns(self, identity, shop_id, token):
        self.calls.append(("chat_owns", token))
        return self.owns

    def chats(self, identity, shop_id):
        return CustomerChats(available=True, messages=[]) if shop_id == SHOP else None


class RecordingChat:
    def __init__(self):
        self.received = []

    def receive(self, session, message):
        self.received.append((session, message))
        return {"status": "ok", "history": [], "shop": {}, "position": 1}

    def reply(self, session, message, handoff=None):
        return 2

    def messages(self, session, after):
        return MessageList(messages=[], waiting=False)


def _chat_client(directory, chat):
    def no_membership(_identity, _tenant):
        raise AssertionError("customer routes must never resolve a workspace membership")

    services = CustomerServices(directory, lambda _token: "buyer@example.com", None, chat, lambda: None)
    return TestClient(create_app(AuthServices(Verifier(), no_membership), customer_services=services))


def test_a_customer_chats_only_in_their_own_session(monkeypatch):
    for name in ("_CHAT_SENDS", "_CHAT_READS", "_CHAT_STARTS"):
        monkeypatch.setattr(customer_api, name, SlidingWindowLimiter(50, 60))
    directory, chat = ChatDirectory(), RecordingChat()
    client = _chat_client(directory, chat)
    base = f"/api/v1/my/shops/{SHOP}/chat"
    assert client.get(base).status_code == 401
    assert client.get(base, headers=BEARER).json() == {"available": True, "messages": []}
    assert client.get(f"/api/v1/my/shops/{UUID(int=5)}/chat", headers=BEARER).status_code == 404
    assert client.post(f"{base}/start", headers=BEARER).json() == {"token": "T" * 22}
    sent = client.post(f"{base}/message", headers=BEARER, json={"token": "T" * 22, "message": "  amar order?  "})
    assert sent.status_code == 200 and chat.received == [(session_hash("T" * 22), "amar order?")]
    assert client.post(f"{base}/messages", headers=BEARER, json={"token": "T" * 22}).status_code == 200
    streamed = client.post(f"{base}/message", headers={**BEARER, "Accept": "text/event-stream"},
                           json={"token": "T" * 22, "message": "hi"})
    assert streamed.text.startswith("event: writing") and "event: done" in streamed.text

    # Someone else's session, or one whose grant was removed, cannot be used.
    other = _chat_client(ChatDirectory(owns=False), RecordingChat())
    for action, body in (("message", {"token": "T" * 22, "message": "hi"}), ("messages", {"token": "T" * 22})):
        for accept in ("application/json", "text/event-stream"):
            assert other.post(f"{base}/{action}", headers={**BEARER, "Accept": accept}, json=body).status_code == 404


def test_a_chat_starts_only_where_the_shop_allows_it(monkeypatch):
    monkeypatch.setattr(customer_api, "_CHAT_STARTS", SlidingWindowLimiter(50, 60))
    off = _chat_client(ChatDirectory("off"), RecordingChat()).post(f"/api/v1/my/shops/{SHOP}/chat/start", headers=BEARER)
    assert off.status_code == 409 and "switched off" in off.json()["detail"]
    missing = _chat_client(ChatDirectory("not_found"), RecordingChat())
    assert missing.post(f"/api/v1/my/shops/{SHOP}/chat/start", headers=BEARER).status_code == 404
