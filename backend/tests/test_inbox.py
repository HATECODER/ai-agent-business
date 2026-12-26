"""The inbox's HTTP contract and the Lead agent's view of it. The database rules are in the integration tests."""

from fastapi.testclient import TestClient
import pytest

from backend.app.agents.registry import AGENTS_BY_ID
from backend.app.agents.tools import TOOLS, AgentServices
from backend.app.ai.runtime import build_context
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole, Permission, require_permission
from backend.app.inbox import InboxRejected
from backend.app.main import create_app
from backend.tests.test_protected_api import FakeVerifier, MutableResolver, headers
from scripts.agent_live_smoke import AUTHORITY, REF, FixtureInbox, fixture_services

KEY = "HT-A0000001"


class FakeInbox(FixtureInbox):
    def __init__(self):
        self.replies = []

    def view(self, authority):
        require_permission(authority, Permission.INBOX_READ)
        return super().view(authority)

    def detail(self, *_args):
        return None

    def reply(self, authority, key, message):
        require_permission(authority, Permission.INBOX_REPLY)
        if key != KEY:
            raise LookupError(key)
        if self.replies:
            raise InboxRejected("This chat is already resolved.")
        self.replies.append(message)


def client(role=MerchantRole.OPERATIONS):
    inbox = FakeInbox()
    app = create_app(AuthServices(FakeVerifier(), MutableResolver(role)), agent_services=AgentServices(inbox=inbox))
    return TestClient(app), inbox


def test_a_member_reads_and_replies():
    api, inbox = client()
    assert api.get("/api/v1/inbox", headers=headers()).json()["tickets"][0]["ticket_key"] == KEY
    path = f"/api/v1/inbox/{KEY}/reply"
    for bad in ("", "   ", "x" * 1001):
        assert api.post(path, json={"message": bad}, headers=headers()).status_code == 422
    assert api.post(path, json={"message": " " + "x" * 998}, headers=headers()).status_code == 204
    assert inbox.replies == ["x" * 998]
    assert api.post(path, json={"message": "late"}, headers=headers()).status_code == 409
    assert api.post("/api/v1/inbox/HT-00000000/reply", json={"message": "hi"}, headers=headers()).status_code == 404
    assert api.get("/api/v1/inbox/HT-00000000", headers=headers()).status_code == 404
    assert api.get("/api/v1/inbox").status_code == 401


@pytest.mark.parametrize("role", [MerchantRole.VIEWER, MerchantRole.FINANCE_VIEWER])
def test_other_roles_have_no_inbox(role):
    api, inbox = client(role)
    assert api.get("/api/v1/inbox", headers=headers()).status_code == 403
    assert api.post(f"/api/v1/inbox/{KEY}/reply", json={"message": "hi"}, headers=headers()).status_code == 403
    assert inbox.replies == []


def test_the_lead_agent_sees_who_waits_but_not_what_visitors_wrote():
    assert "open_tickets" in AGENTS_BY_ID["lead_manager"].tools
    result = TOOLS["open_tickets"].handler(build_context(AUTHORITY, "lead_manager", REF, fixture_services([])), {})
    ticket, = result.data["tickets"]
    assert (ticket["waiting_minutes"], ticket["lead_key"], ticket["needs_reply"]) == (45, "LD-A0000002", True)
    assert "messages" not in ticket
