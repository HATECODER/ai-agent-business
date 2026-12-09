from fastapi.testclient import TestClient

from backend.app.agents.registry import AGENTS_BY_ID
from backend.app.ai.assistant import pick_agent, routable_agents
from backend.app.ai.model import ModelReply, ModelUnavailable, ToolCall
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole
from backend.app.copilot import CopilotAnswer, CopilotQuestion, SourceFact, UnsupportedQuestion
from backend.app.main import create_app
from backend.tests.test_agents import (
    HEADERS,
    LIMITS,
    MemoryProposals,
    ScriptedModel,
    Verifier,
    authority,
    services,
)


def offline_answer(_authority, message, reference_date):
    if "task" not in message.casefold():
        raise UnsupportedQuestion("Ask about restocking, finance, inactive customers, or tasks.")
    return CopilotAnswer(question_type=CopilotQuestion.TASKS, answer="4 tasks need attention.",
                         sources=[SourceFact(label="Tasks", value="4")],
                         reference_date=reference_date, language="English")


class Offline:
    """A configured model that is down."""

    name = "down"

    def __init__(self):
        self.requests = []

    def complete(self, request):
        self.requests.append(request)
        raise ModelUnavailable("InternalServerError", "HTTP 500 boom")


def client(model, role=MerchantRole.OWNER):
    store = MemoryProposals()
    app = create_app(AuthServices(Verifier(), lambda *_: authority(role)),
                     agent_services=services(store), agent_model=model, proposal_store=store,
                     run_limits=LIMITS, copilot_reader=offline_answer)
    return TestClient(app)


def ask(test_client, message):
    return test_client.post("/api/v1/assistant/chat", headers=HEADERS, json={"message": message})


def test_router_reply_parsing_never_leaves_the_allowed_agents():
    options = [AGENTS_BY_ID["finance"], AGENTS_BY_ID["inventory"], AGENTS_BY_ID["employee_assistant"]]
    assert pick_agent('{"agent": "finance"}', options).id == "finance"
    assert pick_agent('```json\n{"agent": "inventory"}\n```', options).id == "inventory"
    assert pick_agent("I would send this to inventory, not finance.", options).id == "inventory"
    assert pick_agent('{"agent": "hr"}', options) is None  # real agent, but not allowed here
    assert pick_agent("no idea", options) is None


def test_routes_to_the_chosen_agent_which_answers_with_its_own_tools():
    model = ScriptedModel(
        ModelReply(content='{"agent": "finance"}'),
        ModelReply(tool_calls=(ToolCall("c1", "finance_today", {}),)),
        ModelReply(content="Today: 2 orders, BDT 5,000 revenue."),
    )
    response = ask(client(model), "What were today's sales?")
    assert response.status_code == 200
    body = response.json()
    assert (body["agent_id"], body["mode"]) == ("finance", "ai")
    assert body["sources"] and "5,000" in body["answer"]
    router = model.requests[0]
    assert router.tools == [] and "- finance:" in router.messages[0]["content"]
    # The specialist ran with finance tools only.
    assert {t["function"]["name"] for t in model.requests[1].tools} == set(AGENTS_BY_ID["finance"].tools)


def test_router_only_offers_agents_the_role_can_open():
    viewer_ids = {a.id for a in routable_agents(authority(MerchantRole.VIEWER))}
    assert "finance" not in viewer_ids and "hr" not in viewer_ids
    model = ScriptedModel(
        ModelReply(content='{"agent": "finance"}'),  # not allowed for this role
        ModelReply(content="Here is what I can help with."),
    )
    response = ask(client(model, MerchantRole.VIEWER), "Show me today's revenue")
    assert response.status_code == 200
    assert response.json()["agent_id"] in viewer_ids
    offered = model.requests[0].messages[0]["content"]
    assert "- finance:" not in offered and "- hr:" not in offered


def test_refusal_makes_no_model_call():
    model = ScriptedModel()
    response = ask(client(model), "Refund ORD-002")
    assert response.status_code == 200 and response.json()["mode"] == "policy"
    assert model.requests == []


def test_model_down_falls_back_offline_or_reports_the_failure():
    down = Offline()
    offline = ask(client(down), "What tasks need attention?")
    assert offline.status_code == 200
    assert (offline.json()["mode"], offline.json()["agent_id"]) == ("offline", "assistant")
    assert offline.json()["answer"] == "4 tasks need attention."
    failed = ask(client(Offline()), "Write a Facebook post about kurtis")
    assert failed.status_code == 502 and "unavailable" in failed.json()["detail"]


def test_no_model_configured_uses_the_offline_answer(monkeypatch):
    monkeypatch.setattr("backend.app.main.model_from_environment", lambda: None)
    test_client = client(None)
    response = ask(test_client, "What tasks need attention?")
    assert response.status_code == 200 and response.json()["mode"] == "offline"
    assert ask(test_client, "Write a Facebook post").status_code == 503


def test_assistant_conversations_can_be_listed():
    response = client(ScriptedModel()).get("/api/v1/agents/assistant/conversations", headers=HEADERS)
    assert response.status_code == 200
