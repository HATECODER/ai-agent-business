"""HTTP contract of the activity timeline; row scoping is covered by the PostgreSQL tests."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi.testclient import TestClient
import pytest

from backend.app.actions import ACTION_APPROVAL_PERMISSION, approvable_actions
from backend.app.api_auth import AuthServices
from backend.app.audit import AuditEvent, AuditPage, AuditUnavailable, visible_event_types
from backend.app.authorization import MerchantRole
from backend.app.main import create_app
from backend.tests.test_protected_api import FakeVerifier, MutableResolver, headers

EVENT_ID = UUID("10000000-0000-0000-0000-0000000000aa")


class FakeReader:
    def __init__(self, fails=False):
        self.fails = fails
        self.calls = []

    def __call__(self, authority, limit, before):
        self.calls.append((authority.tenant_id, limit, before))
        if self.fails:
            raise AuditUnavailable("private database detail")
        return AuditPage(limit=limit, events=[AuditEvent(
            id=EVENT_ID, occurred_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
            event_type="action.executed", target_type="proposal", target_id="p-1", outcome="succeeded",
            action_type="create_task", agent_id="task_manager", actor_email=None, actor_role="owner",
            is_you=True)])


def client(role, reader):
    return TestClient(create_app(AuthServices(FakeVerifier(), MutableResolver(role)), audit_reader=reader))


def test_timeline_passes_the_page_to_the_reader():
    reader = FakeReader()
    response = client(MerchantRole.OWNER, reader).get(f"/api/v1/audit?limit=5&before={EVENT_ID}", headers=headers())
    assert response.status_code == 200
    assert response.json()["events"][0]["event_type"] == "action.executed"
    assert reader.calls == [("10000000-0000-0000-0000-000000000001", 5, EVENT_ID)]


@pytest.mark.parametrize("role", [MerchantRole.FINANCE_VIEWER, MerchantRole.VIEWER])
def test_roles_without_audit_read_are_refused_before_any_read(role):
    reader = FakeReader()
    response = client(role, reader).get("/api/v1/audit", headers=headers())
    assert response.status_code == 403 and reader.calls == []


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "before=not-a-uuid"])
def test_bad_paging_values_are_refused(query):
    assert client(MerchantRole.OWNER, FakeReader()).get(f"/api/v1/audit?{query}", headers=headers()).status_code == 422


def test_reader_failure_is_sanitized():
    response = client(MerchantRole.OWNER, FakeReader(fails=True)).get("/api/v1/audit", headers=headers())
    assert response.status_code == 503
    assert response.json() == {"detail": "Activity unavailable."}


def test_domain_roles_only_cover_their_own_actions():
    def actions(role):
        return set(approvable_actions(MutableResolver(role)(None, headers()["X-BizPilot-Tenant"])))

    def events(role):
        return visible_event_types(MutableResolver(role)(None, headers()["X-BizPilot-Tenant"]))

    assert actions(MerchantRole.OWNER) == actions(MerchantRole.ADMIN) == set(ACTION_APPROVAL_PERMISSION)
    assert actions(MerchantRole.GROWTH) == {"save_draft"}
    assert not actions(MerchantRole.OPERATIONS) & {"save_draft", "record_payment", "request_leave"}
    assert actions(MerchantRole.VIEWER) == set()
    assert events(MerchantRole.OPERATIONS) == ["workflow_rule.updated", "lead.created", "lead.imported",
                                                  "quotation.shared", "quotation.cancelled",
                                                  "follow_up.dismissed", "handoff.assigned", "handoff.resolved"]
    assert events(MerchantRole.GROWTH) == ["lead.created", "lead.imported",
                                                  "quotation.shared", "quotation.cancelled",
                                                  "follow_up.dismissed", "handoff.assigned", "handoff.resolved"]
