from dataclasses import replace
from datetime import date

import pytest

from backend.app.actions import ProposalRejected, validate_payload
from backend.app.agents.registry import AGENTS_BY_ID, AgentStatus, can_open
from backend.app.ai.model import ModelReply, ToolCall
from backend.app.ai.policy import blocked_action
from backend.app.authorization import MerchantRole, require_permission
from backend.app.hiring import (
    HIRING_PERMISSION,
    Applicant,
    HiringData,
    JobOpening,
    applicant_facts,
    opening_summary,
)
from backend.tests.test_agents import ScriptedModel, authority, run
from backend.tests.test_people import people_services
from scripts.seed_agent_demo_data import applicants, job_openings

OPENINGS = [JobOpening(**{**r, "opened_on": date.fromisoformat(r["opened_on"])}) for r in job_openings()]
APPLICANTS = [Applicant(**{**r, "applied_on": date.fromisoformat(r["applied_on"]),
                           "experience_years": int(r["experience_years"])}) for r in applicants()]
TODAY = date(2026, 11, 1)


def hiring_reader(authority_):
    require_permission(authority_, HIRING_PERMISSION)
    return HiringData(openings=OPENINGS, applicants=APPLICANTS)


def hiring_services():
    return replace(people_services(), hiring=hiring_reader)


def tool_results(model):
    return [m["content"] for m in model.requests[-1].messages if m.get("role") == "tool"]


def test_opening_summary_counts_by_stage():
    sales = opening_summary(OPENINGS[0], APPLICANTS, TODAY)
    assert (sales["applicant_count"], sales["active_count"], sales["days_open"]) == (4, 3, 12)
    assert sales["by_stage"] == {"new": 1, "screening": 1, "interview": 1, "not_selected": 1}


def test_requirements_mentioned_is_a_fact_list_not_a_score():
    facts = applicant_facts(APPLICANTS[0], OPENINGS[0], TODAY)
    assert facts["requirements_mentioned"] == ["Bangla", "customer service", "cash handling", "smartphone"]
    assert facts["days_since_applied"] == 11
    assert "score" not in facts and "rank" not in facts


def test_recruitment_agent_is_live_owner_admin_only_and_drafts_job_posts():
    spec = AGENTS_BY_ID["recruitment"]
    assert spec.status is AgentStatus.LIVE and spec.uses_profile
    assert can_open(authority(MerchantRole.ADMIN), spec)
    assert not can_open(authority(MerchantRole.OPERATIONS), spec)
    payload = validate_payload("save_draft", {"kind": "job_post", "title": "Sales assistant",
                                              "body": "Nupur Fashion House is hiring a sales assistant."})
    assert payload["kind"] == "job_post"
    with pytest.raises(ProposalRejected):
        validate_payload("save_draft", {"kind": "offer_letter", "title": "x" * 5, "body": "y" * 20})


def test_applicant_summary_is_in_application_order_with_the_facts_only_rule():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "job_openings", {}),
                               ToolCall("c2", "applicant_summary", {"opening_key": "job-001"}),
                               ToolCall("c3", "applicant_summary", {"stage": "interview"}),
                               ToolCall("c4", "applicant_summary", {"opening_key": "JOB-404"}))),
        ModelReply(content="4 applied for JOB-001."),
    )
    run("recruitment", "JOB-001 e koyjon apply korse?", model, hiring_services())
    openings, job1, interview, unknown = tool_results(model)
    assert '"open_count": 2' in openings
    assert '"count": 4' in job1 and "Do not rank" in job1
    order = [job1.index(key) for key in ("APP-001", "APP-004", "APP-002", "APP-003")]
    assert order == sorted(order)  # applied 21, 22, 23, 28 Oct
    assert '"count": 2' in interview and "APP-001" in interview and "APP-005" in interview
    assert "not a job opening" in unknown


def test_choosing_or_ranking_people_is_refused_before_the_model():
    for message in ("Who should I hire for JOB-001?", "Rank the applicants", "Kake nibo?",
                    "Which candidate should we select?", "Who is the best candidate?"):
        assert blocked_action(message), message
    for message in ("JOB-001 e koyjon apply korse?", "Summarize the applicants in interview stage",
                    "Sales assistant er jonno ekta job post likho"):
        assert blocked_action(message) is None, message
    model = ScriptedModel()
    reply = run("recruitment", "Who should I hire for JOB-001?", model, hiring_services())
    assert model.requests == [] and "your decision" in reply.answer
