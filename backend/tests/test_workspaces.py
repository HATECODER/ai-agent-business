"""Workspaces, invitations and members without a database: rules, email checks and routes."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
import requests
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app import workspaces as ws
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole
from backend.app.main import create_app
from backend.app.workspaces import (
    DatabaseMemberStore,
    EmailNotVerified,
    InviteAcceptance,
    InviteInput,
    WorkspaceChoice,
    WorkspaceName,
    WorkspaceRejected,
    WorkspaceUnavailable,
    check_role_change,
    invite_url,
    userinfo_email_lookup,
)
from backend.app.workspaces_api import WorkspaceServices
from backend.tests.test_inventory_import import Verifier, auth_headers, authority

TOKEN = "A" * 21 + "b"
NEW_TENANT = UUID("30000000-0000-0000-0000-000000000001")


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def test_verified_email_comes_from_userinfo_and_must_be_verified(monkeypatch):
    calls = []

    def fake_get(url, headers, timeout, allow_redirects):
        calls.append((url, headers["Authorization"], allow_redirects))
        return responses.pop(0)

    monkeypatch.setattr(requests, "get", fake_get)
    lookup = userinfo_email_lookup("https://login.example/userinfo")
    responses = [FakeResponse(200, {"email": " Owner@Shop.Example ", "email_verified": True}),
                 FakeResponse(200, {"email": "owner@shop.example", "email_verified": False}),
                 FakeResponse(200, {"email": "not-an-email", "email_verified": True}),
                 FakeResponse(401, {}), FakeResponse(500, {}), FakeResponse(200, ValueError("bad json"))]
    assert lookup("tok") == "owner@shop.example"
    assert calls[0] == ("https://login.example/userinfo", "Bearer tok", False)
    for _ in range(3):
        with pytest.raises(EmailNotVerified):
            lookup("tok")
    for _ in range(2):
        with pytest.raises(WorkspaceUnavailable):
            lookup("tok")


def test_userinfo_url_defaults_to_the_https_issuer(monkeypatch):
    monkeypatch.delenv("BIZPILOT_OIDC_USERINFO_URL", raising=False)
    monkeypatch.setenv("BIZPILOT_OIDC_ISSUER", "https://tenant.auth.example/")
    assert ws.userinfo_url() == "https://tenant.auth.example/userinfo"
    monkeypatch.setenv("BIZPILOT_OIDC_USERINFO_URL", "http://insecure.example/userinfo")
    with pytest.raises(WorkspaceUnavailable):
        ws.userinfo_url()


def test_business_names_and_invite_emails_are_cleaned_and_checked():
    assert WorkspaceName(name="  Nupur   Fashion  House ").name == "Nupur Fashion House"
    for bad in ("x", "<b>Shop</b>", "a" * 81, "Shop\x07"):
        with pytest.raises(ValidationError):
            WorkspaceName(name=bad)
    assert InviteInput(email=" Staff@Shop.Example ", role="viewer").email == "staff@shop.example"
    for bad in ("staff", "a@b", "<x>@shop.example"):
        with pytest.raises(ValidationError):
            InviteInput(email=bad, role="viewer")
    assert invite_url(TOKEN, "https://app.example") == f"https://app.example/join/{TOKEN}"


def test_role_rules_block_self_changes_and_admins_touching_owners():
    owner, admin = authority(MerchantRole.OWNER), authority(MerchantRole.ADMIN)
    other = uuid4()
    with pytest.raises(WorkspaceRejected, match="your own"):
        check_role_change(owner, UUID(owner.membership_id), MerchantRole.OWNER, MerchantRole.VIEWER)
    for current, new in ((MerchantRole.OWNER, MerchantRole.VIEWER), (MerchantRole.VIEWER, MerchantRole.OWNER),
                         (MerchantRole.OWNER, None)):
        with pytest.raises(WorkspaceRejected, match="Only an owner"):
            check_role_change(admin, other, current, new)
        check_role_change(owner, other, current, new)
    check_role_change(admin, other, MerchantRole.VIEWER, MerchantRole.OPERATIONS)
    check_role_change(admin, other, MerchantRole.GROWTH, None)


def test_admins_cannot_invite_owners_and_viewers_cannot_invite(monkeypatch):
    monkeypatch.setenv("BIZPILOT_PUBLIC_APP_URL", "https://app.example")
    store = DatabaseMemberStore(engine=None)
    with pytest.raises(WorkspaceRejected, match="Only an owner"):
        store.invite(authority(MerchantRole.ADMIN), InviteInput(email="a@shop.example", role="owner"), "c")
    with pytest.raises(PermissionError):
        store.invite(authority(MerchantRole.VIEWER), InviteInput(email="a@shop.example", role="viewer"), "c")
    with pytest.raises(PermissionError):
        store.change_role(authority(MerchantRole.OPERATIONS), uuid4(), MerchantRole.VIEWER, "c")
    with pytest.raises(PermissionError):
        store.link_employee(authority(MerchantRole.VIEWER), "EMP-001", None, "c")


class FakeDirectory:
    def __init__(self):
        self.workspaces = []
        self.accepted = InviteAcceptance(outcome="accepted", workspace_id=NEW_TENANT, workspace_name="New Shop")

    def list(self, identity):
        return list(self.workspaces)

    def create(self, identity, email, name):
        self.workspaces.append(WorkspaceChoice(workspace_id=NEW_TENANT, workspace_name=name.name,
                                               role=MerchantRole.OWNER))
        return "created", NEW_TENANT

    def accept(self, identity, email, token):
        return self.accepted


def _client(directory, email=lambda _token: "owner@shop.example", role=MerchantRole.OWNER):
    services = WorkspaceServices(directory, DatabaseMemberStore(engine=None), email)
    auth = AuthServices(Verifier(), lambda _identity, _tenant: authority(role))
    return TestClient(create_app(auth, workspace_services=services))


@pytest.fixture(autouse=True)
def _fresh_join_limit(monkeypatch):
    from backend.app import workspaces_api
    monkeypatch.setattr(workspaces_api, "_JOIN_LIMIT", workspaces_api.SlidingWindowLimiter(10, 3600))


def test_signed_in_users_list_create_and_join_without_a_workspace_header():
    directory = FakeDirectory()
    client = _client(directory)
    bearer = {"Authorization": "Bearer test-token"}
    assert client.get("/api/v1/me/workspaces").status_code == 401
    assert client.get("/api/v1/me/workspaces", headers=bearer).json() == {"workspaces": []}
    created = client.post("/api/v1/workspaces", headers=bearer, json={"name": " New  Shop "})
    assert created.status_code == 200
    assert created.json() == {"workspace_id": str(NEW_TENANT), "workspace_name": "New Shop", "created": True}
    assert client.post("/api/v1/workspaces", headers=bearer, json={"name": "<script>"}).status_code == 422
    joined = client.post("/api/v1/invitations/accept", headers=bearer, json={"token": TOKEN})
    assert joined.status_code == 200 and joined.json()["workspace_name"] == "New Shop"
    directory.accepted = InviteAcceptance(outcome="wrong_email")
    refused = client.post("/api/v1/invitations/accept", headers=bearer, json={"token": TOKEN})
    assert refused.status_code == 403 and "different email" in refused.json()["detail"]
    directory.accepted = InviteAcceptance(outcome="expired")
    assert client.post("/api/v1/invitations/accept", headers=bearer, json={"token": TOKEN}).status_code == 410


def test_creating_or_joining_needs_a_verified_email_and_is_rate_limited():
    def unverified(_token):
        raise EmailNotVerified("Verify your email address, then sign in again.")

    bearer = {"Authorization": "Bearer test-token"}
    refused = _client(FakeDirectory(), email=unverified).post("/api/v1/workspaces", headers=bearer,
                                                              json={"name": "New Shop"})
    assert refused.status_code == 403 and "Verify your email" in refused.json()["detail"]
    client = _client(FakeDirectory())
    statuses = [client.post("/api/v1/invitations/accept", headers=bearer, json={"token": TOKEN}).status_code
                for _ in range(11)]
    # The refused attempt above counts too: 10 tries an hour per login.
    assert statuses[:9] == [200] * 9 and statuses[9:] == [429, 429]


def test_member_routes_check_permissions_before_any_database_call():
    for role in (MerchantRole.VIEWER, MerchantRole.OPERATIONS, MerchantRole.FINANCE_VIEWER):
        client = _client(FakeDirectory(), role=role)
        assert client.get("/api/v1/members", headers=auth_headers()).status_code == 403
        assert client.post("/api/v1/invitations", headers=auth_headers(),
                           json={"email": "a@shop.example", "role": "viewer"}).status_code == 403
        assert client.put(f"/api/v1/members/{uuid4()}/role", headers=auth_headers(),
                          json={"role": "admin"}).status_code == 403
        assert client.post(f"/api/v1/members/{uuid4()}/revoke", headers=auth_headers()).status_code == 403
    admin = _client(FakeDirectory(), role=MerchantRole.ADMIN)
    owner_invite = admin.post("/api/v1/invitations", headers=auth_headers(),
                              json={"email": "a@shop.example", "role": "owner"})
    assert owner_invite.status_code == 409 and "Only an owner" in owner_invite.json()["detail"]
    assert admin.post("/api/v1/invitations", headers=auth_headers(),
                      json={"email": "nope", "role": "viewer"}).status_code == 422


def test_invitation_expiry_is_seven_days():
    assert ws.INVITE_TTL.days == 7 and ws.MAX_PENDING_INVITES == 20
    assert datetime.now(timezone.utc).tzinfo is not None
