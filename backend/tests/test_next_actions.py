"""Follow-up rules at their boundaries, the agent's number check, the daily rule and the HTTP contract."""

from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from backend.app.actions import ProposalRejected, validate_payload
from backend.app.agents.registry import AGENTS_BY_ID
from backend.app.agents.tools import TOOLS
from backend.app.ai.runtime import _run_tool, _Trace, build_context
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole, Permission, require_permission
from backend.app.main import create_app
from backend.app.next_actions import (
    MAX_ACTIONS,
    LeadFacts,
    QuoteFacts,
    TicketFacts,
    follow_up_message,
    follow_up_payload,
    rank_actions,
    usual_gap,
)
from backend.app.workflows import _follow_ups
from backend.tests.test_protected_api import FakeVerifier, MutableResolver, headers
from scripts.agent_live_smoke import AUTHORITY, REF, FixtureLeads, FixtureNextActions, fixture_services

DAY = date(2026, 11, 20)


def ago(days):
    return DAY - timedelta(days=days)


def lead(key="LD-1", **changes):
    return replace(LeadFacts(key=key, name="Mina", status="contacted", score=10, created_on=ago(40),
                             last_contact_on=ago(1)), **changes)


def quote(sent=0, left=10, subject="LD-1"):
    return QuoteFacts("Q-1", subject, "Mina", ago(sent), DAY + timedelta(days=left), "1,800")


def ticket(minutes, subject="LD-1"):
    return TicketFacts("HT-1", subject, "Mina", "discount", minutes)


def rules(leads=(), quotes=(), tickets=(), **options):
    found = rank_actions(list(leads), list(quotes), list(tickets), today=DAY, order_day=DAY, **options)
    return [(a.subject_key, a.rule) for a in found.actions]


# ── rules ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("facts,expected", [
    ({"quotes": [quote(sent=2)]}, None),
    ({"quotes": [quote(sent=3)]}, "quote_unanswered"),
    ({"quotes": [quote(sent=9)], "leads": [lead(last_contact_on=ago(2))]}, None),  # spoken to since
    ({"quotes": [quote(sent=9)], "leads": [lead(last_contact_on=ago(3))]}, "quote_unanswered"),
    ({"quotes": [quote(left=3)]}, None),
    ({"quotes": [quote(left=2)]}, "quote_expiring"),
    ({"quotes": [quote(left=0)]}, "quote_expiring"),
    ({"quotes": [quote(sent=9, left=-1)]}, None),  # no longer valid
    ({"quotes": [quote(left=1)], "leads": [lead(last_contact_on=DAY)]}, None),
    ({"tickets": [ticket(119)]}, None),
    ({"tickets": [ticket(120)]}, "open_handoff"),
    ({"leads": [lead(follow_up_on=DAY + timedelta(days=1))]}, None),
    ({"leads": [lead(follow_up_on=DAY)]}, "follow_up_due"),
    ({"leads": [lead(follow_up_on=ago(4), last_contact_on=ago(5))]}, "follow_up_due"),
    ({"leads": [lead(follow_up_on=ago(4), last_contact_on=ago(4))]}, None),  # done
    ({"leads": [lead(score=60, last_contact_on=ago(4))]}, None),
    ({"leads": [lead(score=60, last_contact_on=ago(5))]}, "hot_lead_idle"),
    ({"leads": [lead(score=59, last_contact_on=ago(5))]}, None),
    ({"leads": [lead(score=60, last_contact_on=None, created_on=ago(5))]}, "hot_lead_idle"),
])
def test_each_rule_at_its_boundary(facts, expected):
    assert [rule for _, rule in rules(**facts)] == ([expected] if expected else [])


def test_a_won_customer_returns_only_after_their_usual_gap():
    days = (ago(50), ago(40), ago(20))  # every 15 days on average
    assert usual_gap(days) == 15 and usual_gap(days[:1]) is None and usual_gap((DAY, DAY)) is None
    won = lead(status="won", order_days=days, last_contact_on=ago(20))
    assert rules([won]) == [("LD-1", "reorder_due")]
    assert rules([replace(won, order_days=(ago(45), ago(30), ago(15)))]) == []  # exactly the gap
    assert rules([replace(won, last_contact_on=ago(2))]) == []


def test_a_demo_business_date_moves_only_the_order_rule():
    """On staging orders are dated by the pinned business date and leads by the real clock."""
    buyer = lead(status="won", order_days=(ago(60), ago(50)), last_contact_on=ago(30))
    for order_day, expected in ((ago(50), []), (ago(41), []), (ago(39), ["reorder_due"])):
        found = rank_actions([buyer, lead("LD-2", score=80, last_contact_on=ago(6))], [], [], today=DAY, order_day=order_day)
        assert [a.rule for a in found.actions] == ["hot_lead_idle", *expected]


@pytest.mark.parametrize("status", ["won", "lost"])
def test_closed_leads_are_left_out(status):
    closed = lead(status=status, score=90, follow_up_on=ago(1), last_contact_on=ago(9))
    assert rules([closed], [quote(sent=5)], [ticket(500)]) == []


def test_one_action_per_person_most_urgent_first():
    people = [lead(f"LD-{n}", score=60 + n, last_contact_on=ago(9)) for n in range(1, 13)]
    found = rank_actions(people, [quote(sent=5, left=1, subject="LD-3")], [ticket(300, "LD-3"), ticket(300, "HT-1")],
                         today=DAY, order_day=DAY)
    assert [a.subject_key for a in found.actions[:4]] == ["LD-3", "HT-1", "LD-12", "LD-11"]
    assert len(found.actions) == MAX_ACTIONS and found.hidden == 3
    assert found.actions[0].rule == "open_handoff" and found.actions[1].lead_key is None


def test_a_lead_and_its_customer_are_one_person():
    both = {"leads": [lead(follow_up_on=DAY)], "quotes": [quote(sent=4, subject="CUST-1")], "people": {"LD-1": "CUST-1"}}
    assert rules(**both) == [("CUST-1", "quote_unanswered")]
    assert rules(**both, dismissed={"LD-1": 1}) == rules(**both, dismissed={"CUST-1": 1, "LD-1": 2}) == []
    found = rank_actions(both["leads"], [], [], today=DAY, order_day=DAY, people=both["people"], drafted=frozenset({"CUST-1"}))
    assert [a.drafted_today for a in found.actions] == [True]


def test_not_today_hides_a_person_unless_something_more_urgent_comes_up():
    due = [lead(follow_up_on=DAY)]
    assert rules(due, dismissed={"LD-1": 2}) == [] and rules(due, dismissed={"LD-2": 1}) == [("LD-1", "follow_up_due")]
    assert rules(due, [quote(left=1)], dismissed={"LD-1": 2}) == [("LD-1", "quote_expiring")]
    assert rules(due, [quote(left=1)], dismissed={"LD-1": 1}) == []


# ── drafts ──────────────────────────────────────────────────────────────────

def test_only_a_follow_up_names_a_person_and_older_drafts_keep_their_hash():
    payload = follow_up_payload("LD-1", "Mina", "Hello Mina, how are you?")
    assert validate_payload("save_draft", payload)["follow_up_for"] == "LD-1"
    message = {"kind": "message", "title": "Hello", "body": "Hello there, friend"}
    assert set(validate_payload("save_draft", message)) == {"kind", "title", "body", "channel"}
    for bad in ({**message, "kind": "follow_up"}, {**message, "follow_up_for": "LD-1", "follow_up_on": "2026-11-01"},
                {**payload, "follow_up_on": None}, {**payload, "follow_up_for": "<b>"}):
        with pytest.raises(ProposalRejected):
            validate_payload("save_draft", bad)


def agent():
    proposals = []
    context = build_context(AUTHORITY, "follow_up", REF, fixture_services(proposals))
    return context, lambda name, **args: _run_tool(name, args, AGENTS_BY_ID["follow_up"], context, _Trace(), TOOLS)


def test_a_draft_may_only_use_numbers_a_tool_returned():
    context, call = agent()
    # Nothing was read yet, so even the right total is refused.
    assert "no tool returned" in call("propose_follow_up", person_key="LD-A0000002", message="Your total is ৳1,800.")
    call("next_actions")
    for invented in ("Special price ৳1,500 only!", "আপনার জন্য ১০% ছাড়", "Dam 15 hazar taka", "Call 01799999999"):
        assert "no tool returned" in call("propose_follow_up", person_key="LD-A0000002", message=invented)
    assert context.proposals == []
    saved = call("propose_follow_up", person_key="ld-a0000002", message="Jamal bhai, Q-2026-0001 er total ৳1,800. Nite chan?")
    assert '"status": "pending"' in saved and context.proposals[0].payload["follow_up_for"] == "LD-A0000002"
    assert "error" in call("propose_follow_up", person_key="LD-NOBODY", message="Hello, how are you?")


def test_the_daily_rule_drafts_once_per_person_and_leaves_chats_to_the_inbox():
    actions = rank_actions([lead(follow_up_on=DAY), lead("LD-2", follow_up_on=DAY)], [], [ticket(200, "HT-1")],
                           today=DAY, order_day=DAY, drafted=frozenset({"LD-2"}))
    services = SimpleNamespace(next_actions=SimpleNamespace(list=lambda *_: actions), profile=None)
    message, drafts = _follow_ups(services, AUTHORITY, DAY, {})
    assert [p["follow_up_for"] for _, p in drafts] == ["LD-1"] and "3 people" in message
    assert all(validate_payload(kind, payload) for kind, payload in drafts)


def test_every_rule_with_a_draft_has_a_message_without_a_price():
    action = FixtureNextActions(FixtureLeads()).list(AUTHORITY, REF).actions[0]
    for rule in ("quote_expiring", "quote_unanswered", "follow_up_due", "hot_lead_idle", "reorder_due"):
        message = follow_up_message(action.model_copy(update={"rule": rule}), "Nupur")
        assert "Nupur" in message and "৳" not in message


# ── HTTP ────────────────────────────────────────────────────────────────────

class FakeActions(FixtureNextActions):
    def __init__(self):
        super().__init__(FixtureLeads())
        self.dismissed = []

    def list(self, authority, today):
        require_permission(authority, Permission.LEADS_READ)
        return super().list(authority, REF)

    def dismiss(self, _authority, action, reason, _correlation):
        self.dismissed.append((action.subject_key, reason))
        return REF + timedelta(days=3)


def client(role=MerchantRole.OPERATIONS):
    services = replace(fixture_services([]), next_actions=FakeActions())
    return TestClient(create_app(AuthServices(FakeVerifier(), MutableResolver(role)), agent_services=services)), services


def test_member_routes():
    api, services = client()
    listed = api.get("/api/v1/next-actions", headers=headers()).json()
    assert [a["rule"] for a in listed["actions"]] == ["quote_unanswered", "follow_up_due"]
    path = "/api/v1/next-actions/LD-A0000002"
    assert api.post(f"{path}/dismiss", json={"reason": " busy "}, headers=headers()).json() == {"dismissed_until": "2026-11-04"}
    assert services.next_actions.dismissed == [("LD-A0000002", "busy")]
    drafted = api.post(f"{path}/draft", headers=headers())
    assert drafted.status_code == 200 and drafted.json()["payload"]["kind"] == "follow_up"
    assert api.post("/api/v1/next-actions/LD-NOBODY/draft", headers=headers()).status_code == 404
    assert api.get("/api/v1/next-actions").status_code == 401


def test_a_viewer_can_read_but_not_act():
    api, services = client(MerchantRole.VIEWER)
    assert api.get("/api/v1/next-actions", headers=headers()).status_code == 200
    for action, body in (("draft", None), ("dismiss", {"reason": ""})):
        assert api.post(f"/api/v1/next-actions/LD-A0000002/{action}", json=body, headers=headers()).status_code == 403
    assert services.next_actions.dismissed == []
