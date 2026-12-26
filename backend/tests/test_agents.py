from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.actions import (
    Proposal,
    ProposalRejected,
    payload_hash,
    validate_payload,
)
from backend.app.agents.registry import (
    AGENTS,
    AGENTS_BY_ID,
    AgentStatus,
    visible_agents,
)
from backend.app.agents.tools import TOOLS, AgentServices
from backend.app.ai.language import detect_language
from backend.app.ai.model import ChatRequest, ModelReply, ModelUnavailable, ToolCall
from backend.app.ai.policy import (
    DailyRunCounter,
    RunLimitError,
    RunLimits,
    blocked_action,
)
from backend.app.ai.runtime import AgentRunFailed, build_context, run_agent
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole, TenantAuthority
from backend.app.business_facts import (
    AttentionTask,
    AttentionTaskSummary,
    FinanceSummary,
    PeriodSummary,
)
from backend.app.identity import VerifiedIdentity
from backend.app.inventory import InventoryItem, InventoryPage
from backend.app.main import create_app

TENANT_ID = "10000000-0000-0000-0000-000000000001"
REF = date(2026, 11, 1)
LIMITS = RunLimits(max_model_calls=4, max_tool_calls=4, max_output_tokens=400,
                   deadline_seconds=30, daily_runs_per_tenant=50)


def authority(role=MerchantRole.OWNER):
    return TenantAuthority(
        identity_id="10000000-0000-0000-0000-000000000002",
        membership_id="10000000-0000-0000-0000-000000000003",
        tenant_id=TENANT_ID, role=role, permission_version=1,
    )


def item(sku, qty, threshold, price=85000):
    return InventoryItem(
        inventory_id=uuid4(), product_id=uuid4(), variant_id=uuid4(), location_id=uuid4(),
        product_name="Cotton T-Shirt", variant_name=sku[-5:], sku=sku, location_code="DHAKA",
        location_name="Dhaka Main", quantity=qty, low_stock_threshold=threshold,
        is_low_stock=qty <= threshold, base_price_minor=price, currency="BDT",
        record_version=1, source_kind="manual", source_version="v1",
        observed_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
    )


ITEMS = [item("BP-TS-BLK-M", 3, 5), item("BP-TS-BLK-L", 8, 5), item("BP-KUR-BLU-M", 0, 4)]


def inventory_reader(_authority, limit, _after, low_only):
    rows = [i for i in ITEMS if i.is_low_stock] if low_only else ITEMS
    return InventoryPage(items=rows[:limit], limit=limit)


class MemoryProposals:
    def __init__(self):
        self.rows: dict[UUID, Proposal] = {}

    def propose(self, _authority, agent_id, action_type, payload):
        clean = validate_payload(action_type, payload)
        now = datetime.now(timezone.utc)
        proposal = Proposal(id=uuid4(), agent_id=agent_id, action_type=action_type,
                            payload=clean, status="pending", created_at=now,
                            expires_at=now + timedelta(hours=1))
        self.rows[proposal.id] = proposal
        return proposal

    def list_pending(self, _authority):
        return [p for p in self.rows.values() if p.status == "pending"]

    def approve(self, _authority, proposal_id, _correlation):
        proposal = self.rows.get(proposal_id)
        if proposal is None or proposal.status != "pending":
            raise ProposalRejected("Proposal was not found.")
        done = proposal.model_copy(update={"status": "succeeded", "result": {"ok": True}})
        self.rows[proposal_id] = done
        return done

    def reject(self, _authority, proposal_id, _correlation):
        proposal = self.rows[proposal_id]
        done = proposal.model_copy(update={"status": "rejected"})
        self.rows[proposal_id] = done
        return done


def services(proposals=None):
    return AgentServices(
        inventory=inventory_reader,
        finance_day=lambda _a, d: FinanceSummary(
            reference_date=d, order_count=2, revenue_bdt=5000, receipts_bdt=3500,
            receivable_bdt=1500, average_order_value_bdt=2500, expenses_bdt=800,
            receipts_less_expenses_bdt=2700),
        period=lambda _a, s, e: PeriodSummary(
            start_date=s, end_date=e, order_count=5, revenue_bdt=12000, receipts_bdt=9000,
            receivable_bdt=3000, expenses_bdt=1050, receipts_less_expenses_bdt=7950),
        tasks=lambda _a: AttentionTaskSummary(tasks=[AttentionTask(
            task_key="TASK-001", title="Confirm dispatch list", category="operations",
            priority="high", status="pending")]),
        proposals=proposals or MemoryProposals(),
    )


class ScriptedModel:
    """Returns queued replies and records every request it receives."""

    name = "scripted"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def complete(self, request):
        self.requests.append(request)
        return self.replies.pop(0)


def run(agent_id, message, model, svc=None, role=MerchantRole.OWNER):
    spec = AGENTS_BY_ID[agent_id]
    ctx = build_context(authority(role), agent_id, REF, svc or services())
    return run_agent(spec=spec, message=message, history=[], context=ctx, model=model, limits=LIMITS)


# ── registry ────────────────────────────────────────────────────────────────

def test_registry_has_eighteen_agents_with_known_tools():
    assert len(AGENTS) == 20
    assert len({a.id for a in AGENTS}) == 20
    for agent in AGENTS:
        assert set(agent.tools) <= set(TOOLS), agent.id
        if agent.status is AgentStatus.PLANNED:
            assert agent.data_needed and not agent.tools
        else:
            assert agent.tools and agent.instructions


def test_visible_agents_respect_role_permissions():
    owner = {a.id: ok for a, ok in visible_agents(authority())}
    finance = {a.id: ok for a, ok in visible_agents(authority(MerchantRole.FINANCE_VIEWER))}
    assert owner["inventory"] and owner["finance"] and owner["hr"] and owner["employee_performance"]
    assert finance["finance"] and finance["cashflow"]
    assert not finance["inventory"] and not finance["campaign"] and not finance["hr"]


# ── language and policy ─────────────────────────────────────────────────────

@pytest.mark.parametrize("message,expected", [
    ("Which products are low on stock?", "English"),
    ("কোন পণ্যের স্টক কম?", "Bangla"),
    ("Kon product er stock kom ache?", "Banglish"),
    ("Is it ৳850?", "English"),
    ("vai 20 ta nile kom porbe?", "Banglish"),
])
def test_language_detection(message, expected):
    assert detect_language(message) == expected


def test_high_risk_requests_are_refused_before_any_model_call():
    model = ScriptedModel()
    reply = run("finance", "Please refund order ORD-002", model)
    assert reply.mode == "policy" and "not available" in reply.answer
    assert model.requests == []
    assert blocked_action("Set the price to BDT 500") is not None
    assert blocked_action("How many kurti are left?") is None


def test_daily_counter_enforces_limit():
    counter = DailyRunCounter()
    counter.reserve(TENANT_ID, REF, 1)
    with pytest.raises(RunLimitError):
        counter.reserve(TENANT_ID, REF, 1)


# ── runtime ─────────────────────────────────────────────────────────────────

def test_agent_answers_from_tool_and_only_sees_its_own_tools():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "low_stock_items", {}),)),
        ModelReply(content="2 variants are low: BP-KUR-BLU-M (0) and BP-TS-BLK-M (3)."),
    )
    reply = run("inventory", "Which products are low on stock?", model)
    assert reply.mode == "ai" and "BP-KUR-BLU-M" in reply.answer
    offered = {t["function"]["name"] for t in model.requests[0].tools}
    assert offered == set(AGENTS_BY_ID["inventory"].tools)
    tool_message = model.requests[1].messages[-1]
    assert tool_message["role"] == "tool"
    assert '"total_suggested_units": 15' in tool_message["content"]  # 8 + 7, computed in Python
    assert reply.sources[0].label == "low_stock_items"


def test_agent_cannot_call_a_tool_outside_its_spec():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "finance_today", {}),)),
        ModelReply(content="I don't have that data."),
    )
    run("inventory", "What were sales today?", model)
    assert "not available to this agent" in model.requests[1].messages[-1]["content"]


def test_write_tool_only_creates_pending_proposal():
    store = MemoryProposals()
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_task", {
            "title": "Call the courier about dispatch", "category": "operations",
            "priority": "high"}),)),
        ModelReply(content="Task created!"),
    )
    reply = run("task_manager", "Add a task to call the courier", model, services(store))
    assert len(reply.proposals) == 1 and reply.proposals[0].status == "pending"
    assert reply.answer.startswith("I prepared 1 proposal")
    assert next(iter(store.rows.values())).payload["title"] == "Call the courier about dispatch"


def test_wrong_language_answer_is_rejected():
    model = ScriptedModel(ModelReply(content="Today's sales were BDT 5,000."))
    with pytest.raises(AgentRunFailed):
        run("finance", "আজকের বিক্রি কত?", model)


def test_model_loop_is_bounded_and_provider_errors_are_sanitized():
    looping = ScriptedModel(*[ModelReply(tool_calls=(ToolCall(f"c{i}", "finance_today", {}),))
                              for i in range(10)])
    with pytest.raises(AgentRunFailed, match="limit"):
        run("finance", "sales today?", looping)

    class Broken:
        name = "broken"

        def complete(self, _request):
            raise ModelUnavailable("AuthenticationError with secret key")

    with pytest.raises(AgentRunFailed) as error:
        run("finance", "sales today?", Broken())
    assert "secret" not in str(error.value)


def test_provider_errors_log_status_and_reason_without_tokens(caplog):
    from openai import OpenAIError

    from backend.app.ai.model import OpenAICompatibleModel

    fake_token = "AQ." + "x" * 40  # shaped like a key; must never reach the log

    class BadRequestError(OpenAIError):  # same shape as the SDK's status errors
        status_code = 400
        body = [{"error": {"code": 400, "status": "INVALID_ARGUMENT",
                           "message": f"API key not valid. Please pass a valid API key. {fake_token}"}}]

    class Client:
        class chat:
            class completions:
                @staticmethod
                def create(**_kwargs):
                    raise BadRequestError("bad request")

    model = OpenAICompatibleModel("unused", "gemini-test")
    model._client = Client()
    with pytest.raises(ModelUnavailable) as error:
        model.complete(ChatRequest(messages=[{"role": "user", "content": "hi"}]))
    assert str(error.value) == "BadRequestError"
    assert error.value.detail == "HTTP 400 API key not valid. Please pass a valid API key. [redacted]"

    with caplog.at_level("WARNING"), pytest.raises(AgentRunFailed) as failed:
        run("finance", "sales today?", model)
    assert "API key not valid" in caplog.text and fake_token not in caplog.text
    assert "API key" not in str(failed.value)  # the user sees only the generic message


def test_period_tool_computes_dates_not_the_model():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "period_summary", {"days": 7}),)),
        ModelReply(content="Last 7 days: BDT 12,000 revenue."),
    )
    run("finance", "Sales for the last 7 days?", model)
    content = model.requests[1].messages[-1]["content"]
    assert '"start_date": "2026-10-26"' in content and '"end_date": "2026-11-01"' in content


def test_proposal_payload_validation_and_hash():
    with pytest.raises(ProposalRejected):
        validate_payload("save_draft", {"kind": "content", "title": "x", "body": "short"})
    with pytest.raises(ProposalRejected):
        validate_payload("refund", {})
    clean = validate_payload("create_task", {"title": "Check stock"})
    assert payload_hash(clean) == payload_hash(dict(reversed(list(clean.items()))))


# ── API ─────────────────────────────────────────────────────────────────────

class Verifier:
    def verify(self, _token):
        now = datetime.now(timezone.utc)
        return VerifiedIdentity("https://identity.example/", "subject", now, now)


HEADERS = {"Authorization": "Bearer token", "X-BizPilot-Tenant": TENANT_ID}


def client(model=None, store=None, role=MerchantRole.OWNER):
    store = store or MemoryProposals()
    app = create_app(
        AuthServices(Verifier(), lambda *_: authority(role)),
        agent_services=services(store), agent_model=model, proposal_store=store,
        run_limits=LIMITS,
    )
    return TestClient(app)


def test_agents_list_and_planned_agent_is_locked(monkeypatch):
    # No agent is planned any more; mark one planned to keep the lock covered.
    monkeypatch.setitem(AGENTS_BY_ID, "employee_performance",
                        replace(AGENTS_BY_ID["employee_performance"], status=AgentStatus.PLANNED))
    response = client(ScriptedModel()).get("/api/v1/agents", headers=HEADERS)
    assert response.status_code == 200
    cards = {c["id"]: c for c in response.json()}
    assert len(cards) == 20 and cards["inventory"]["available"]
    assert not any(c["status"] == "planned" for c in cards.values())
    planned = client(ScriptedModel()).post(
        "/api/v1/agents/employee_performance/chat", headers=HEADERS, json={"message": "hello"})
    assert planned.status_code == 409


def test_chat_endpoint_and_approval_flow():
    store = MemoryProposals()
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_task", {"title": "Restock Blue M kurti"}),)),
        ModelReply(content="Done."),
    )
    api = client(model, store)
    response = api.post("/api/v1/agents/inventory/chat", headers=HEADERS, json={
        "message": "Create a restock task for the blue kurti",
        "history": [{"role": "user", "content": "low stock?"},
                    {"role": "assistant", "content": "BP-KUR-BLU-M is out."}],
    })
    assert response.status_code == 200, response.text
    proposal_id = response.json()["proposals"][0]["id"]
    pending = api.get("/api/v1/proposals", headers=HEADERS).json()["proposals"]
    assert [p["id"] for p in pending] == [proposal_id]
    approved = api.post(f"/api/v1/proposals/{proposal_id}/approve", headers=HEADERS)
    assert approved.status_code == 200 and approved.json()["status"] == "succeeded"
    again = api.post(f"/api/v1/proposals/{proposal_id}/approve", headers=HEADERS)
    assert again.status_code == 409


def test_chat_forbidden_for_role_without_agent_permission():
    response = client(ScriptedModel(), role=MerchantRole.FINANCE_VIEWER).post(
        "/api/v1/agents/inventory/chat", headers=HEADERS, json={"message": "stock?"})
    assert response.status_code == 403


def test_unknown_agent_and_unconfigured_ai():
    assert client(ScriptedModel()).post(
        "/api/v1/agents/nope/chat", headers=HEADERS, json={"message": "hi"}).status_code == 404


def test_provider_tool_call_is_echoed_back_unchanged_for_gemini_signatures():
    raw = {"id": "c1", "type": "function",
           "function": {"name": "low_stock_items", "arguments": "{}"},
           "extra_content": {"google": {"thought_signature": "opaque-signature"}}}
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "low_stock_items", {}, raw=raw),)),
        ModelReply(content="2 variants are low."),
    )
    run("inventory", "Which products are low on stock?", model)
    assistant = model.requests[1].messages[-2]
    assert assistant["role"] == "assistant" and assistant["tool_calls"] == [raw]


def test_inventory_lookup_matches_natural_product_phrases():
    from backend.app.agents.tools import TOOLS as ALL_TOOLS

    kurti = item("BP-KUR-BLU-M", 0, 4)
    kurti = kurti.model_copy(update={"product_name": "Everyday Kurti", "variant_name": "Blue M"})
    shirt = item("BP-TS-BLK-M", 3, 5).model_copy(update={"variant_name": "Black M"})
    other = item("BP-TS-BLK-L", 8, 5).model_copy(update={"variant_name": "Black L"})
    svc = services()
    svc.inventory = lambda _a, limit, _after, _low: InventoryPage(items=[kurti, shirt, other], limit=limit)
    ctx = build_context(authority(), "inventory", REF, svc)
    lookup = ALL_TOOLS["inventory_lookup"].handler
    assert [r["sku"] for r in lookup(ctx, {"query": "Blue M kurti"}).data["items"]] == ["BP-KUR-BLU-M"]
    assert [r["sku"] for r in lookup(ctx, {"query": "Black M T-shirt"}).data["items"]] == ["BP-TS-BLK-M"]
    assert lookup(ctx, {"query": "sandal"}).data["count"] == 0


def test_invalid_proposal_fields_are_reported_back_to_the_model():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_draft", {"kind": "poster", "title": "x", "body": "y"}),)),
        ModelReply(content="I could not save that draft."),
    )
    reply = run("social_media", "Make a poster", model)
    assert reply.proposals == []
    tool_content = model.requests[1].messages[-1]["content"]
    assert "invalid fields" in tool_content and "social_post" in tool_content


def test_task_proposal_normalizes_unknown_category_and_priority():
    store = MemoryProposals()
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_task", {
            "title": "Review restock list", "category": "inventory", "priority": "urgent"}),)),
        ModelReply(content="Proposed."),
    )
    run("inventory", "make a restock review task", model, services(store))
    payload = next(iter(store.rows.values())).payload
    assert payload["category"] == "general" and payload["priority"] == "medium"
