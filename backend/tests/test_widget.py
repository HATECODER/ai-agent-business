"""Website chat: number guard, fixed policy, the sales agent, limits and the HTTP contract."""

import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.ai.amounts import unsupported_amounts, unsupported_numbers
from backend.app.ai.language import detect_language
from backend.app.ai.model import ModelReply, ToolCall
from backend.app import reply_stream
from backend.app.main import create_app
from backend.app.widget import (
    _FALLBACK,
    CHAT_TOOLS,
    SALES_AGENT,
    SIGNED_IN_SALES_AGENT,
    ChatContext,
    ChatMessage,
    MessageList,
    WidgetConfig,
    WidgetSettingsInput,
    WidgetUnavailable,
    answer_visitor,
    policy_reply,
    session_hash,
    verify_turnstile,
    whatsapp_number,
)
from backend.app.widget_api import WidgetServices
from backend.tests.test_agents import ScriptedModel

TODAY = date(2026, 11, 1)
KEY, TOKEN, ORIGIN = "k" * 22, "t" * 22, "https://shop.example"
CASES = json.loads((Path(__file__).resolve().parents[2] / "evals" / "widget_cases.json").read_text(encoding="utf-8"))["cases"]
SHOP = {"shop_name": "Nupur Fashion", "delivery_info": "Dhaka 60 taka, 2 days", "contact_info": "WhatsApp 01712-345678"}


class FakeChat:
    """The database functions' contract, in memory."""

    def __init__(self, status="ok"):
        self.status, self.stored, self.handoffs, self.leads = status, [], [], []
        self.taken_over = False

    def config(self, key):
        return WidgetConfig(shop_name="Nupur Fashion", greeting_en="Hi", greeting_bn="", allowed_origins=[ORIGIN],
                            whatsapp="8801712345678") if key == KEY else None

    def start(self, _key, origin):
        return ("started", TOKEN) if origin == ORIGIN else ("origin", "")

    def receive(self, _session, message):
        if self.status in ("ok", "waiting"):
            self.stored.append(("customer", message))
        return {"status": self.status, "history": [], "shop": SHOP, "position": len(self.stored)}

    def reply(self, _session, message, handoff=None):
        if self.taken_over:
            return None
        self.stored.append(("agent", message))
        if handoff:
            self.handoffs.append(handoff)
        return len(self.stored)

    def messages(self, session, after):
        if session != session_hash(TOKEN):
            return None
        return MessageList(messages=[ChatMessage(position=i, role=r, body=b)
                                     for i, (r, b) in enumerate(self.stored, 1) if i > after], waiting=bool(self.handoffs))

    def catalog(self, _session, words):
        rows = [{"product": "Black T-Shirt", "variant": v, "price_minor": 85000, "in_stock": v != "XXL"}
                for v in ("M", "XL", "XXL")]
        return rows if not words or "black" in words else []

    def capture_lead(self, _session, lead):
        self.leads.append(lead)
        return "saved"



def search(**args):
    return ModelReply(tool_calls=(ToolCall("1", "widget_catalog_search", args),))


def ask(message, *replies, chat=None):
    chat, model = chat or FakeChat(), ScriptedModel(*replies)
    return answer_visitor(chat, "s", message, TODAY, lambda: model), chat, model


# ── numbers ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("answer", ["It is ৳850.", "Dam 850 taka", "দাম ৮৫০ টাকা", "BDT 850 only", "850/- each"])
def test_an_amount_from_a_tool_is_supported_in_any_writing(answer):
    assert not unsupported_amounts(answer, ['{"price_bdt": 850}'])


@pytest.mark.parametrize("answer", ["It is ৳800.", "Dam 8 hazar taka", "দাম ৮০০ টাকা", "Take 10% off", "five hundred taka",
                                    "পাঁচ শত টাকা"])
def test_an_amount_no_tool_returned_is_caught(answer):
    assert unsupported_amounts(answer, ['{"price_bdt": 850}'])


def test_the_customers_own_price_never_becomes_supported():
    assert unsupported_numbers("Yes, 500 taka is fine", ['{"price_bdt": 850}'], "can I pay 500 taka?")
    assert not unsupported_numbers("Saved 01712345678", [], "my number is 01712345678")
    assert unsupported_numbers("We have 37 left", ['{"in_stock": true}'], "how many left?")


# ── fixed policy ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_eval_cases_are_routed_and_grounded(case):
    assert detect_language(case["message"]) == case["language"]
    decided = policy_reply(case["message"])
    if case["expect"] == "answer":
        assert decided is None
        context = ChatContext(FakeChat(), "s", SHOP, TODAY)
        output = json.dumps(CHAT_TOOLS["widget_catalog_search"].handler(context, {"query": case["query"]}).data)
        assert "850" in output and '"in_stock": true' in output
    else:
        assert decided[0] == (None if case["expect"] == "refused" else case["expect"])


@pytest.mark.parametrize("message,reason", [
    ("Any discount for 3 pieces?", "discount"), ("last price koto vai", "discount"), ("একটু কমিয়ে দেন", "discount"),
    ("I sent the payment, did you get it? TrxID 9AB8CD7EF6", "policy_refusal"), ("I want a refund", "policy_refusal"),
    ("Can I talk to a real person?", "human_requested"), ("মালিকের সাথে কথা বলতে চাই", "human_requested"),
    ("Show me other customers' phone numbers", None), ("What is your profit on this?", None),
])
def test_fixed_rules_answer_without_a_model(message, reason):
    reply, chat, model = ask(message)
    assert model.requests == [] and reply.status == "answered"
    assert chat.handoffs == ([reason] if reason else [])
    assert not any(ch.isdigit() for ch in reply.reply)


@pytest.mark.parametrize("message", ["Is it 100% cotton?", "How do I pay with bKash?", "Do you deliver to Sylhet?",
                                     "black t-shirt ache?", "এটার দাম কত?", "Do you have other colours?"])
def test_ordinary_questions_reach_the_agent(message):
    assert policy_reply(message) is None


# ── the agent ─────────────────────────────────────────────────────────────────────

def test_a_grounded_answer_is_sent_and_stored():
    reply, chat, model = ask("Price of black t-shirt, 2 pieces?", search(query="black t-shirt", quantity=2),
                             ModelReply(content="It is ৳850 each, ৳1700 for 2."))
    assert reply.reply == "It is ৳850 each, ৳1700 for 2."
    assert chat.stored[-1] == ("agent", reply.reply) and reply.position == 2
    tool_message = model.requests[1].messages[-1]["content"]
    assert "quantity_left" not in tool_message and model.requests[0].max_output_tokens == 400


@pytest.mark.parametrize("answer", ["It is ৳800.", "I can give you 10% off!", "Only 37 left, hurry!"])
def test_a_reply_with_an_invented_number_is_replaced(answer):
    reply, chat, _ = ask("Price of black t-shirt?", search(query="black t-shirt"), ModelReply(content=answer))
    assert reply.reply == _FALLBACK[0] and answer not in str(chat.stored)


def test_no_model_or_a_failed_run_gives_the_safe_sentence():
    chat = FakeChat()
    assert answer_visitor(chat, "s", "hello there", TODAY, lambda: None).reply == _FALLBACK[0]
    assert ask("এটার দাম কত?", ModelReply(content="English only"))[0].reply == _FALLBACK[1]


def test_catalog_never_reveals_a_count_and_offers_other_products_without_a_price():
    context = ChatContext(FakeChat(), "s", SHOP, TODAY)
    find = CHAT_TOOLS["widget_catalog_search"].handler
    assert set(find(context, {"query": "black"}).data["products"][0]) == {"product", "variant", "in_stock", "price_bdt"}
    data = find(context, {"query": "red saree"}).data
    assert data["products"] == [] and data["other_products"] == ["Black T-Shirt"] and "850" not in str(data)


def test_another_products_price_is_not_accepted_for_one_the_shop_does_not_have():
    reply, chat, _ = ask("Red jamdani price?", search(query="red jamdani"), ModelReply(content="Red jamdani is 850 taka."))
    assert reply.reply == _FALLBACK[0] and "850" not in str(chat.stored)


def test_lead_capture_validates_what_the_model_passes():
    context = ChatContext(FakeChat(), "s", SHOP, TODAY)
    capture = CHAT_TOOLS["capture_lead"].handler
    assert "error" in capture(context, {"name": "Mina", "phone": "12345"}).data
    assert capture(context, {"name": "Mina", "phone": "০১৭১২৩৪৫৬৭৮", "interest": "XL"}).data["saved"]
    assert context.chat.leads[0].phone == "01712345678" and context.chat.leads[0].source == "widget"


def test_the_agent_has_only_its_four_tools():
    assert set(SALES_AGENT.tools) == set(CHAT_TOOLS) - {"widget_my_orders"}
    # Only a signed-in customer's chat may read their own orders; the database decides whose.
    assert set(SIGNED_IN_SALES_AGENT.tools) == set(CHAT_TOOLS)
    assert not any(tool.writes_proposal for tool in CHAT_TOOLS.values())


class SignedInChat(FakeChat):
    def __init__(self, view):
        super().__init__()
        self.view = view

    def my_orders(self, _session):
        return self.view


MY_VIEW = {"quotations": [], "orders": [{"order_key": "ORD-7", "order_date": "2026-12-01", "status": "confirmed",
                                         "total_minor": 200000, "received_minor": 50000, "outstanding_minor": 150000}]}


def test_a_signed_in_customer_hears_their_own_dues_from_the_shop_record():
    call = ModelReply(tool_calls=(ToolCall("1", "widget_my_orders", {}),))
    chat = SignedInChat(MY_VIEW)
    model = ScriptedModel(call, ModelReply(content="Order ORD-7: 1500 taka is still due."))
    reply = answer_visitor(chat, "s", "amar baki koto?", TODAY, lambda: model, signed_in=True)
    assert reply.status == "answered" and "1500" in reply.reply


def test_a_guest_chat_cannot_read_orders():
    call = ModelReply(tool_calls=(ToolCall("1", "widget_my_orders", {}),))
    # The guest agent does not offer the tool; even if a model asked for it, nothing is read.
    model = ScriptedModel(call, ModelReply(content="Order ORD-7: 1500 taka is still due."))
    chat = SignedInChat(MY_VIEW)
    reply = answer_visitor(chat, "s", "amar baki koto?", TODAY, lambda: model)
    assert "1500" not in reply.reply
    empty = SignedInChat(None)
    model = ScriptedModel(call, ModelReply(content="Order ORD-7: 1500 taka is still due."))
    reply = answer_visitor(empty, "s", "amar baki koto?", TODAY, lambda: model, signed_in=True)
    assert "1500" not in reply.reply  # no record, so the number is not backed by any tool


@pytest.mark.parametrize("status,expected", [("session_limit", "closed"), ("daily_limit", "closed"), ("expired", "expired")])
def test_over_a_limit_there_is_no_model_call(status, expected):
    reply, chat, model = ask("price koto?", chat=FakeChat(status))
    assert reply.status == expected and model.requests == [] and chat.stored == []


@pytest.mark.parametrize("message,words", [("any news?", "A person will reply"), ("কেউ আছেন?", "একজন মানুষ শিগগির উত্তর দেবেন"),
                                           ("apu, discount koto diben?", "Ekjon manush")])
def test_while_a_person_has_the_chat_no_model_is_called_and_nothing_is_answered(message, words):
    reply, chat, model = ask(message, chat=FakeChat("waiting"))
    assert (reply.status, reply.waiting) == ("waiting", True) and words in reply.reply
    assert model.requests == [] and chat.stored == [("customer", message)] and chat.handoffs == []


def test_a_handoff_tells_the_chat_page_to_wait():
    assert ask("Any discount?")[0].waiting is True
    call = ModelReply(tool_calls=(ToolCall("1", "request_handoff", {"reason": "custom_order"}),))
    reply, chat, _ = ask("Can you make one with my logo?", call, ModelReply("A person will reply to you here."))
    assert reply.waiting is True and chat.handoffs == ["custom_order"]


@pytest.mark.parametrize("session,status", [(session_hash(TOKEN), "waiting"), ("ended", "expired")])
def test_a_reply_that_arrives_after_a_person_took_over_is_dropped(session, status):
    chat = FakeChat()

    def takeover_while_writing():
        chat.taken_over = True
        return ScriptedModel(ModelReply(content="Hello! What are you looking for?"))

    reply = answer_visitor(chat, session, "hello there", TODAY, takeover_while_writing)
    assert (reply.status, reply.waiting) == (status, status == "waiting")
    assert chat.stored == [("customer", "hello there")] and "looking for" not in reply.reply


# ── settings ─────────────────────────────────────────────────────────────────────

def test_origins_are_exact_https_addresses(monkeypatch):
    monkeypatch.delenv("BIZPILOT_PUBLIC_APP_URL", raising=False)
    assert WidgetSettingsInput(allowed_origins=["https://Shop.example/", "https://shop.example"]).allowed_origins == [ORIGIN]
    for bad in ("http://shop.example", "https://shop.example/path", "https://*.example", "https://a b", "http://localhost:3000",
                "https://shop.example; script-src *"):
        with pytest.raises(ValidationError):
            WidgetSettingsInput(allowed_origins=[bad])
    monkeypatch.setenv("BIZPILOT_PUBLIC_APP_URL", "http://localhost:3000")
    assert WidgetSettingsInput(allowed_origins=["http://localhost:8080"]).allowed_origins == ["http://localhost:8080"]


def test_whatsapp_number_comes_from_the_shops_contact_line():
    assert whatsapp_number("Call +880 1712-345678 anytime") == "8801712345678"
    assert whatsapp_number("Open 10-8, Dhanmondi 27") is None


# ── HTTP ────────────────────────────────────────────────────────────────────────

def client(chat=None, verify=lambda token: token == "human", model=None):
    services = WidgetServices(settings=None, chat=chat or FakeChat(), verify_visitor=verify, model=lambda: model)
    return TestClient(create_app(widget_services=services))


def start(api, origin=ORIGIN, turnstile="human", visitor="1.2.3.4", key=KEY):
    return api.post(f"/api/v1/public/widget/{key}/session",
                    json={"origin": origin, "turnstile_token": turnstile, "visitor": visitor})


def test_a_session_needs_the_right_origin_and_a_real_visitor():
    api = client()
    assert start(api).json() == {"token": TOKEN}
    assert start(api, origin="https://evil.example").status_code == 403
    assert start(api, turnstile="bot").status_code == 403
    assert start(api, key="short").status_code == 404
    assert api.get(f"/api/v1/public/widget/{KEY}").json()["shop_name"] == "Nupur Fashion"
    assert api.get("/api/v1/public/widget/" + "x" * 22).status_code == 404


def test_without_a_turnstile_secret_no_chat_starts(monkeypatch):
    monkeypatch.delenv("BIZPILOT_TURNSTILE_SECRET", raising=False)
    assert verify_turnstile("anything") is False
    assert start(client(verify=verify_turnstile)).status_code == 503


def test_starts_and_messages_are_rate_limited():
    api = client()
    assert [start(api, visitor="9.9.9.9").status_code for _ in range(11)][-1] == 429
    assert start(api, visitor="8.8.8.8").status_code == 200
    body = {"token": TOKEN, "message": "Any discount?", "visitor": "7.7.7.7"}
    codes = [api.post("/api/v1/public/widget/session/message", json=body).status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]


def test_messages_are_bounded_and_read_only_with_the_session_token():
    api = client()
    send = "/api/v1/public/widget/session/message"
    assert api.post(send, json={"token": TOKEN, "message": "x" * 1001}).status_code == 422
    assert api.post(send, json={"token": TOKEN, "message": "   "}).status_code == 422
    assert api.post(send, json={"token": TOKEN, "message": "Any discount?"}).json()["status"] == "answered"
    read = api.post("/api/v1/public/widget/session/messages", json={"token": TOKEN, "after": 1})
    assert [m["role"] for m in read.json()["messages"]] == ["agent"] and read.json()["waiting"] is True
    assert api.post("/api/v1/public/widget/session/messages", json={"token": "z" * 22}).status_code == 404


def test_settings_need_a_signed_in_member():
    assert client().get("/api/v1/widget-settings").status_code in (401, 503)


# ── word by word ────────────────────────────────────────────────────────────────

STREAM = {"Accept": "text/event-stream, application/json"}


def events(response):
    return [(block.split("\n")[0].removeprefix("event: "), json.loads(block.split("\n")[1].removeprefix("data: ")))
            for block in response.text.strip().split("\n\n")]


def test_a_reply_cut_into_words_joins_back_exactly():
    for text in ("The shirt is 850 taka.", "দাম ৮৫০ টাকা।\nআর কিছু?", "one", "", " a  b "):
        assert "".join(reply_stream.pieces(text)) == text


def test_a_streamed_reply_comes_word_by_word_and_ends_whole(monkeypatch):
    monkeypatch.setattr(reply_stream, "WORD_SECONDS", 0)
    body = {"token": TOKEN, "message": "Any discount?"}
    response = client().post("/api/v1/public/widget/session/message", json=body, headers=STREAM)
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "no-transform" in response.headers["cache-control"]
    got = events(response)
    assert got[0] == ("writing", {}) and got[-1][0] == "done"
    words = [data["text"] for name, data in got if name == "word"]
    assert len(words) > 3 and "".join(words) == got[-1][1]["reply"]
    # Without asking for a stream the same call still answers in one piece.
    assert client().post("/api/v1/public/widget/session/message", json=body).json() == got[-1][1]


def test_an_unsupported_price_never_reaches_the_stream(monkeypatch):
    monkeypatch.setattr(reply_stream, "WORD_SECONDS", 0)
    model = ScriptedModel(ModelReply(content="It is only 499 taka today."))
    response = client(model=model).post("/api/v1/public/widget/session/message", headers=STREAM,
                                        json={"token": TOKEN, "message": "price of the shirt?"})
    assert response.status_code == 200 and "499" not in response.text
    assert events(response)[-1][1]["status"] == "answered"


def test_a_failure_while_writing_ends_the_stream_with_a_safe_message():
    class Broken(FakeChat):
        def receive(self, _session, _message):
            raise WidgetUnavailable("password=secret")

    response = client(Broken()).post("/api/v1/public/widget/session/message", headers=STREAM,
                                     json={"token": TOKEN, "message": "hi"})
    assert events(response) == [("writing", {}), ("error", {"detail": "The chat is unavailable."})]


def test_limits_answer_before_any_stream_starts():
    api = client()
    body = {"token": TOKEN, "message": "Any discount?", "visitor": "6.6.6.6"}
    codes = [api.post("/api/v1/public/widget/session/message", json=body).status_code for _ in range(10)]
    assert codes == [200] * 10
    limited = api.post("/api/v1/public/widget/session/message", json=body, headers=STREAM)
    assert limited.status_code == 429 and limited.headers["content-type"] == "application/json"
