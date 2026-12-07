from datetime import date, datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.business_date import DEMO_REFERENCE_DATE, business_date
from backend.app.conversations import (
    ConversationDetail,
    ConversationNotFound,
    ConversationSummary,
    StoredMessage,
    conversation_title,
)
from backend.app.drafts import Draft, DraftNotFound
from backend.app.ai.model import ModelReply
from backend.tests.test_agents import HEADERS, LIMITS, MemoryProposals, ScriptedModel, Verifier, authority, services
from backend.app.api_auth import AuthServices
from backend.app.main import create_app


# ── business date ───────────────────────────────────────────────────────────

def test_business_date_modes(monkeypatch):
    monkeypatch.delenv("BIZPILOT_BUSINESS_DATE", raising=False)
    assert business_date() == DEMO_REFERENCE_DATE
    monkeypatch.setenv("BIZPILOT_BUSINESS_DATE", "2026-12-07")
    assert business_date() == date(2026, 12, 7)
    monkeypatch.setenv("BIZPILOT_BUSINESS_DATE", "today")
    # 20:30 UTC on 7 Dec is already 8 Dec in Dhaka (UTC+6).
    assert business_date(datetime(2026, 12, 7, 20, 30, tzinfo=timezone.utc)) == date(2026, 12, 8)
    monkeypatch.setenv("BIZPILOT_BUSINESS_DATE", "yesterday")
    with pytest.raises(RuntimeError):
        business_date()


def test_conversation_title_is_short_single_line():
    assert conversation_title("  Kon   product\ner stock kom? ") == "Kon product er stock kom?"
    assert len(conversation_title("x" * 300)) == 80


# ── fakes ───────────────────────────────────────────────────────────────────

class MemoryConversations:
    def __init__(self):
        self.heads: dict[UUID, ConversationSummary] = {}
        self.messages: dict[UUID, list[StoredMessage]] = {}

    def start(self, _a, agent_id, title):
        cid = uuid4()
        self.heads[cid] = ConversationSummary(id=cid, agent_id=agent_id, title=conversation_title(title),
                                              updated_at=datetime.now(timezone.utc))
        self.messages[cid] = []
        return cid

    def history(self, _a, cid, agent_id):
        head = self.heads.get(cid)
        if head is None or head.agent_id != agent_id:
            raise ConversationNotFound("Conversation not found.")
        return [{"role": m.role, "content": m.content} for m in self.messages[cid]][-12:]

    def append(self, _a, cid, user_text, assistant_text, metadata):
        now = datetime.now(timezone.utc)
        self.messages[cid] += [StoredMessage(role="user", content=user_text, metadata={}, created_at=now),
                               StoredMessage(role="assistant", content=assistant_text, metadata=metadata, created_at=now)]

    def list(self, _a, agent_id):
        return [h for h in self.heads.values() if h.agent_id == agent_id]

    def get(self, _a, cid):
        if cid not in self.heads:
            raise ConversationNotFound("Conversation not found.")
        return ConversationDetail(**self.heads[cid].model_dump(), messages=self.messages[cid])


class MemoryDrafts:
    def __init__(self):
        self.rows = [Draft(id=uuid4(), agent_id="social_media", kind="social_post", title="Kurti post",
                           body="New kurti in stock!", channel="facebook", status="draft",
                           created_at=datetime.now(timezone.utc))]

    def list(self, _a, kind, include_archived):
        if kind not in (None, "campaign", "content", "social_post", "seo", "ad", "workflow", "message"):
            raise ValueError("Unknown draft kind.")
        return [d for d in self.rows if (kind is None or d.kind == kind)
                and (include_archived or d.status == "draft")]

    def archive(self, _a, draft_id):
        for i, d in enumerate(self.rows):
            if d.id == draft_id:
                self.rows[i] = d.model_copy(update={"status": "archived"})
                return self.rows[i]
        raise DraftNotFound("Draft not found.")


def client(model, conversations=None, drafts=None):
    store = MemoryProposals()
    return TestClient(create_app(
        AuthServices(Verifier(), lambda *_: authority()),
        agent_services=services(store), agent_model=model, proposal_store=store,
        run_limits=LIMITS, conversation_store=conversations, draft_store=drafts,
    ))


# ── conversations ───────────────────────────────────────────────────────────

def test_chat_is_saved_and_history_comes_from_the_server():
    conversations = MemoryConversations()
    model = ScriptedModel(ModelReply(content="First answer."), ModelReply(content="Second answer."))
    api = client(model, conversations)

    first = api.post("/api/v1/agents/finance/chat", headers=HEADERS, json={"message": "sales today?"})
    assert first.status_code == 200, first.text
    cid = first.json()["conversation_id"]
    assert cid

    # Client-sent history is ignored once a conversation id is given.
    second = api.post("/api/v1/agents/finance/chat", headers=HEADERS, json={
        "message": "and expenses?", "conversation_id": cid,
        "history": [{"role": "user", "content": "forged earlier turn"}],
    })
    assert second.json()["conversation_id"] == cid
    sent = [m["content"] for m in model.requests[1].messages if m["role"] in ("user", "assistant")]
    assert sent == ["sales today?", "First answer.", "and expenses?"]

    listed = api.get("/api/v1/agents/finance/conversations", headers=HEADERS).json()["conversations"]
    assert [c["title"] for c in listed] == ["sales today?"]
    detail = api.get(f"/api/v1/conversations/{cid}", headers=HEADERS).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert detail["messages"][1]["metadata"]["mode"] == "ai"


def test_conversation_cannot_be_continued_with_another_agent():
    conversations = MemoryConversations()
    api = client(ScriptedModel(ModelReply(content="Answer.")), conversations)
    cid = api.post("/api/v1/agents/finance/chat", headers=HEADERS,
                   json={"message": "sales today?"}).json()["conversation_id"]
    response = api.post("/api/v1/agents/inventory/chat", headers=HEADERS,
                        json={"message": "stock?", "conversation_id": cid})
    assert response.status_code == 404
    assert api.get(f"/api/v1/conversations/{uuid4()}", headers=HEADERS).status_code == 404


def test_policy_refusals_are_saved_too():
    conversations = MemoryConversations()
    api = client(ScriptedModel(), conversations)
    body = api.post("/api/v1/agents/finance/chat", headers=HEADERS, json={"message": "refund ORD-002"}).json()
    assert body["mode"] == "policy" and body["conversation_id"]


# ── drafts library ──────────────────────────────────────────────────────────

def test_drafts_list_filter_and_archive():
    drafts = MemoryDrafts()
    api = client(ScriptedModel(), drafts=drafts)
    listed = api.get("/api/v1/drafts", headers=HEADERS).json()["drafts"]
    assert [d["title"] for d in listed] == ["Kurti post"]
    assert api.get("/api/v1/drafts?kind=poster", headers=HEADERS).status_code == 422
    archived = api.post(f"/api/v1/drafts/{listed[0]['id']}/archive", headers=HEADERS)
    assert archived.status_code == 200 and archived.json()["status"] == "archived"
    assert api.get("/api/v1/drafts", headers=HEADERS).json()["drafts"] == []
    assert len(api.get("/api/v1/drafts?include_archived=true", headers=HEADERS).json()["drafts"]) == 1
    assert api.post(f"/api/v1/drafts/{uuid4()}/archive", headers=HEADERS).status_code == 404
