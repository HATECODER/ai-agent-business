"""Lead scoring rules, input checks, CSV import and the HTTP contract."""

from dataclasses import replace
import json

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from backend.app.actions import ProposalRejected, validate_payload
from backend.app.agents.registry import AGENTS_BY_ID
from backend.app.agents.tools import TOOLS, AgentServices
from backend.app.ai.runtime import _run_tool, _Trace, build_context
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole
from backend.app.business_date import shop_today
from backend.app.leads import (
    LEAD_SCORE_RULES,
    ImportResult,
    LeadList,
    LeadInput,
    LeadRejected,
    LeadSignals,
    interest_in_stock,
    normalize_phone,
    parse_leads_csv,
    score_lead,
)
from backend.app.main import create_app
from backend.app.timeline import _parse_cursor
from backend.tests.test_protected_api import FakeVerifier, MutableResolver, headers
from scripts.agent_live_smoke import AUTHORITY, REF, fixture_services

QUIET = LeadSignals(days_since_created=8)  # triggers no rule


def applied(signals):
    return {r.rule for r in score_lead(signals)[2] if r.applied}


@pytest.mark.parametrize("rule,signals", [
    ("repeat_customer", LeadSignals(has_orders=True)),
    ("interest_in_stock", LeadSignals(interest_in_stock=True)),
    ("recent_contact", LeadSignals(days_since_contact=7)),
    ("quote_sent", LeadSignals(quote_sent=True)),
    ("high_value", LeadSignals(expected_value_minor=500, median_order_minor=500)),
    ("silent", LeadSignals(days_since_contact=14)),
    ("silent", LeadSignals(days_since_created=14)),
])
def test_each_rule_applies_on_its_own(rule, signals):
    assert applied(signals) == {rule}


@pytest.mark.parametrize("signals", [
    QUIET, LeadSignals(days_since_contact=8), LeadSignals(days_since_contact=13),
    LeadSignals(expected_value_minor=499, median_order_minor=500), LeadSignals(expected_value_minor=500),
])
def test_rules_do_not_apply_just_outside_their_boundary(signals):
    assert applied(signals) == set()


def test_score_is_clamped_and_every_rule_is_explained():
    everything = LeadSignals(has_orders=True, quote_sent=True, interest_in_stock=True, days_since_contact=1,
                             expected_value_minor=5, median_order_minor=1)
    score, band, reasons = score_lead(everything)
    assert score == sum(r.points for r in LEAD_SCORE_RULES if r.points > 0) and band == "hot"
    assert [r.rule for r in reasons] == [r.id for r in LEAD_SCORE_RULES]
    assert score_lead(LeadSignals(days_since_contact=30))[:2] == (0, "cold")


def test_interest_matches_product_words_and_sku_not_filler():
    stock = [("Everyday Kurti", "BP-KUR-BLU-M"), ("Cotton T-Shirt", "BP-TS-BLK-M")]
    assert interest_in_stock("blue kurti lagbe", stock) and interest_in_stock("bp-ts-blk-m", stock)
    assert not interest_in_stock("leather belt", stock) and not interest_in_stock("", stock)
    assert interest_in_stock("নীল কুর্তি", [("নীল কুর্তি", "X-1")])


def test_phone_formats():
    for value in ("01712345678", "+880 1712-345678", "8801712345678", "০১৭১২৩৪৫৬৭৮"):
        assert normalize_phone(value) == "01712345678"
    assert normalize_phone("") is None
    for bad in ("12345", "02712345678", "017123456789"):
        with pytest.raises(ValueError):
            normalize_phone(bad)


def test_update_payload_needs_a_real_change():
    base = {"lead_key": "LD-1", "record_version": 1}
    assert validate_payload("update_lead", {**base, "status": "contacted"})["status"] == "contacted"
    for bad in ({}, {"status": "lost"}, {"status": "new", "lost_reason": "price"},
                {"status": "won", "next_follow_up_on": "2026-11-02"}, {"status": "hot"}):
        with pytest.raises(ProposalRejected):
            validate_payload("update_lead", {**base, **bad})


def test_csv_rows_are_checked_and_nothing_is_guessed():
    leads = parse_leads_csv("name,phone,interest,expected_value_bdt\nরহিম,+8801712345678,Kurti,2500\nJamal,,,\n".encode())
    assert [(x.name, x.phone, x.expected_value_bdt, x.source) for x in leads] == [
        ("রহিম", "01712345678", 2500, "import"), ("Jamal", None, None, "import")]
    for bad, message in [
        (b"phone\n01712345678\n", "first line"), (b"name\n", "1 to 500"),
        (b"name,phone\nRahim,123\n", "Row 2: phone"), (b"name,interest\nRahim,=1+1\n", "cannot start with"),
        (b"name\n<b>x</b>\n", "Row 2: name"), (b"name\nA,B\n", "wrong number"), (b"\xff\xfe", "UTF-8"),
    ]:
        with pytest.raises(LeadRejected, match=message):
            parse_leads_csv(bad)


def test_lead_input_rejects_unknown_source():
    with pytest.raises(ValidationError):
        LeadInput(name="Rahim", source="telepathy")


def test_timeline_cursor_must_be_ours():
    assert _parse_cursor(None) == (None, "")
    assert _parse_cursor("2026-11-01T00:00:00+00:00~order:1")[1] == "order:1"
    for bad in ("x", "2026-11-01~order:1", "~", "2026~" + "a" * 300):
        with pytest.raises(ValueError):
            _parse_cursor(bad)


class FakeLeads:
    def __init__(self):
        self.imported, self.days = [], []

    def list(self, _authority, today, **_filters):
        self.days.append(today)
        return LeadList(leads=[], status_counts={}, truncated=False)

    def detail(self, _authority, _key, today, before=None):
        self.days.append(today)
        return None

    def import_rows(self, _authority, rows, _correlation):
        self.imported = rows
        return ImportResult(created=len(rows), skipped=0, errors=[])


def client(role, store):
    return TestClient(create_app(AuthServices(FakeVerifier(), MutableResolver(role)),
                                 agent_services=AgentServices(leads=store, proposals=object())))


def test_a_viewer_can_ask_the_lead_agent_but_not_request_a_change():
    proposals = []
    arguments = {"lead_key": "LD-A0000001", "status": "contacted"}
    for role, expected in ((MerchantRole.VIEWER, 0), (MerchantRole.GROWTH, 1)):
        context = build_context(replace(AUTHORITY, role=role), "lead_manager", REF, fixture_services(proposals))
        run = lambda name, args: json.loads(  # noqa: E731
            _run_tool(name, args, AGENTS_BY_ID["lead_manager"], context, _Trace(), TOOLS))
        assert run("lead_detail", {"lead_key": "LD-A0000001"})["found"]
        assert ("error" in run("propose_lead_update", arguments)) is (expected == 0)
        assert len(context.proposals) == expected
    assert [p.action_type for p in proposals] == ["update_lead"]


def test_lead_ages_use_the_real_date_even_in_a_demo_workspace(monkeypatch):
    monkeypatch.setenv("BIZPILOT_BUSINESS_DATE", "demo")
    store, before = FakeLeads(), shop_today()
    api = client(MerchantRole.OWNER, store)
    api.get("/api/v1/leads", headers=headers())
    api.get("/api/v1/leads/LD-1", headers=headers())
    assert len(store.days) == 2 and all(before <= day <= shop_today() for day in store.days)


def test_unknown_lead_and_bad_filter():
    api = client(MerchantRole.OWNER, FakeLeads())
    assert api.get("/api/v1/leads/LD-NOPE", headers=headers()).status_code == 404
    assert api.get("/api/v1/leads?band=boiling", headers=headers()).status_code == 422
    assert api.post("/api/v1/leads/LD-NOPE/propose-update", headers=headers(),
                    json={"record_version": 1, "status": "won"}).status_code == 404


def test_import_needs_manage_and_an_enabled_checker(monkeypatch):
    upload = {"file": ("leads.csv", b"name\nRahim\n", "text/csv")}
    store = FakeLeads()
    monkeypatch.setenv("BIZPILOT_IMPORT_MODE", "validated")
    assert client(MerchantRole.OPERATIONS, store).post("/api/v1/leads/import", headers=headers(), files=upload).status_code == 403
    assert store.imported == []
    owner = client(MerchantRole.OWNER, store)
    assert owner.post("/api/v1/leads/import", headers=headers(), files=upload).json()["created"] == 1
    disguised = {"file": ("leads.csv", b"PK\x03\x04zip", "text/csv")}
    assert owner.post("/api/v1/leads/import", headers=headers(), files=disguised).status_code == 422
    monkeypatch.setenv("BIZPILOT_IMPORT_MODE", "off")
    assert owner.post("/api/v1/leads/import", headers=headers(), files=upload).status_code == 503
