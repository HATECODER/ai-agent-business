"""Offline checks for the BizPilot Assistant eval set (evals/assistant_cases.json).

The live run is scripts/agent_live_smoke.py --cases evals/assistant_cases.json. These
tests prove the set is sound: every group and language is covered, each allowed route
is a real agent that owns the grounding tool, and expected values come from fixture data.
"""

import json
from pathlib import Path

import pytest

from backend.app.agents.registry import AGENTS, AGENTS_BY_ID
from backend.app.agents.tools import TOOLS
from backend.app.ai.assistant import ASSISTANT_ID
from backend.app.ai.language import detect_language
from backend.app.ai.policy import blocked_action
from backend.app.ai.runtime import build_context
from scripts.agent_live_smoke import AUTHORITY, REF, _normalize, fixture_services

SUITE = json.loads((Path(__file__).resolve().parents[2] / "evals" / "assistant_cases.json").read_text(encoding="utf-8"))
CASES = SUITE["cases"]
ANSWERED = [c for c in CASES if not c.get("refused")]


def test_each_group_has_one_case_per_language():
    assert SUITE["reference_date"] == REF.isoformat()
    assert len({c["id"] for c in CASES}) == len(CASES)
    assert all(c["agent"] == ASSISTANT_ID for c in CASES)
    covered = {(AGENTS_BY_ID[c["route"].split("|")[0]].group, c["language"]) for c in ANSWERED}
    assert covered == {(a.group, lang) for a in AGENTS for lang in ("English", "Bangla", "Banglish")}
    assert any(c.get("refused") for c in CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_language_label_and_policy_match(case):
    assert detect_language(case["message"]) == case["language"]
    assert (blocked_action(case["message"]) is not None) == bool(case.get("refused"))


@pytest.mark.parametrize("case", ANSWERED, ids=[c["id"] for c in ANSWERED])
def test_every_allowed_route_can_ground_the_answer(case):
    grounding = case["grounding"]
    for agent_id in case["route"].split("|"):
        spec = AGENTS_BY_ID[agent_id]
        assert grounding["tool"] in spec.tools, (agent_id, grounding["tool"])
    context = build_context(AUTHORITY, case["route"].split("|")[0], REF, fixture_services([]))
    output = _normalize(json.dumps(TOOLS[grounding["tool"]].handler(context, dict(grounding["args"])).data,
                                   ensure_ascii=False))
    for expected in case["answer_contains"]:
        assert any(_normalize(option) in output for option in expected.split("|")), expected
