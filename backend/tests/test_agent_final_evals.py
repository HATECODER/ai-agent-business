"""Offline checks for the final agent eval set (evals/agent_final_cases.json).

The live model run is scripts/agent_live_smoke.py --cases ...; these tests prove the
set itself is sound: full coverage, correct language labels, refusals that really
refuse, and expected values that come from the fixture data through each agent's
own tools.
"""

import json
from collections import Counter
from pathlib import Path

import pytest

from backend.app.actions import ACTION_PAYLOADS
from backend.app.agents.registry import AGENTS, AGENTS_BY_ID
from backend.app.agents.tools import TOOLS
from backend.app.ai.language import detect_language
from backend.app.ai.policy import blocked_action
from backend.app.ai.runtime import build_context
from scripts.agent_live_smoke import AUTHORITY, REF, _normalize, fixture_services

EVAL_FILE = Path(__file__).resolve().parents[2] / "evals" / "agent_final_cases.json"
SUITE = json.loads(EVAL_FILE.read_text(encoding="utf-8"))
CASES = SUITE["cases"]
ANSWERED = [c for c in CASES if not c.get("refused")]
REFUSED = [c for c in CASES if c.get("refused")]
LANGUAGES = ("English", "Bangla", "Banglish")


def test_every_agent_has_one_case_per_language():
    assert SUITE["reference_date"] == REF.isoformat()
    assert len({c["id"] for c in CASES}) == len(CASES)
    coverage = Counter((c["agent"], c["language"]) for c in ANSWERED)
    assert set(coverage) == {(a.id, lang) for a in AGENTS for lang in LANGUAGES}
    # The plan asks for four follow-up cases: one more, for writing a message.
    assert {key for key, count in coverage.items() if count > 1} == {("follow_up", "Banglish")}
    assert {c["language"] for c in REFUSED} == set(LANGUAGES)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_language_label_and_policy_match(case):
    assert detect_language(case["message"]) == case["language"]
    if case.get("refused"):
        assert blocked_action(case["message"]), case["message"]
    else:
        assert blocked_action(case["message"]) is None, case["message"]


@pytest.mark.parametrize("case", ANSWERED, ids=[c["id"] for c in ANSWERED])
def test_expected_values_come_from_the_agents_own_tool(case):
    spec = AGENTS_BY_ID[case["agent"]]
    grounding = case["grounding"]
    assert grounding["tool"] in spec.tools
    context = build_context(AUTHORITY, spec.id, REF, fixture_services([]))
    result = TOOLS[grounding["tool"]].handler(context, dict(grounding["args"]))
    output = _normalize(json.dumps(result.data, ensure_ascii=False))
    for text in grounding["contains"]:
        assert _normalize(text) in output, text
    # Every value the answer must contain is visible in that tool output.
    for expected in case["answer_contains"]:
        assert any(_normalize(option) in output for option in expected.split("|")), expected


@pytest.mark.parametrize("case", [c for c in ANSWERED if c["proposal"]],
                         ids=[c["id"] for c in ANSWERED if c["proposal"]])
def test_proposal_cases_name_a_real_action_the_agent_can_propose(case):
    assert case["proposal"] in ACTION_PAYLOADS
    assert any(TOOLS[name].writes_proposal for name in AGENTS_BY_ID[case["agent"]].tools)
