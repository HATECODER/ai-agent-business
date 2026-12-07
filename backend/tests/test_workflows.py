from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

from backend.app.actions import ProposalRejected, validate_payload
from backend.app.ai.model import ModelReply, ToolCall
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole, Permission, require_permission
from backend.app.business_facts import (
    AttentionTask,
    AttentionTaskSummary,
    InactiveCustomerSummary,
    UnpaidOrder,
    UnpaidOrderSummary,
)
from backend.app.business_profile import BusinessProfile
from backend.app.main import create_app
from backend.app.workflows import (
    RULES,
    WorkflowRuleInvalid,
    _rule,
    run_workflows,
    validate_params,
)
from backend.tests.test_agents import (
    HEADERS,
    LIMITS,
    REF,
    MemoryProposals,
    ScriptedModel,
    Verifier,
    authority,
    run,
    services,
)


class MemoryWorkflows:
    def __init__(self, enabled=()):
        self.rows = {r: {"enabled": r in enabled, "params": {}, "last_run_at": None,
                         "last_run_summary": None} for r in RULES}
        self.runs = []

    def list(self, authority_):
        require_permission(authority_, Permission.TASKS_READ)
        return [_rule(r, row) for r, row in self.rows.items()]

    def save(self, authority_, rule_type, enabled, params, _corr):
        require_permission(authority_, Permission.TASKS_MANAGE)
        clean = validate_params(rule_type, params)
        self.rows[rule_type].update(enabled=enabled, params=clean)
        return _rule(rule_type, self.rows[rule_type])

    def record_run(self, authority_, summaries):
        self.runs.append(summaries)
        for rule_type, summary in summaries.items():
            self.rows[rule_type]["last_run_summary"] = summary


UNPAID = UnpaidOrderSummary(reference_date=REF, total_outstanding_bdt=2500, orders=[
    UnpaidOrder(order_key="ORD-002", customer_key="CUST-003", order_date=REF, status="delivered",
                total_bdt=3000, received_bdt=1500, outstanding_bdt=1500, days_outstanding=0),
    UnpaidOrder(order_key="ORD-009", customer_key="CUST-007", order_date=date(2026, 10, 20),
                status="delivered", total_bdt=1000, received_bdt=0, outstanding_bdt=1000,
                days_outstanding=12),
])


def wf_services(store=None, proposals=None, tasks=None):
    return replace(
        services(proposals),
        unpaid_orders=lambda _a, _d: UNPAID,
        inactive_customers=lambda _a, d, days: InactiveCustomerSummary(
            reference_date=d, inactive_days=days, inactive_customer_keys=["CUST-002", "CUST-004"]),
        profile=lambda _a: BusinessProfile(shop_name="Nupur Fashion House", payment_methods="bKash"),
        workflows=store,
        **({"tasks": tasks} if tasks else {}),
    )


def test_params_are_validated_per_rule():
    assert validate_params("unpaid_reminder", {}) == {"min_days": 0}
    assert validate_params("inactive_winback", {"days": 45}) == {"days": 45}
    assert validate_params("low_stock_task", {}) == {}
    for rule_type, params in (("unpaid_reminder", {"min_days": 91}), ("inactive_winback", {"days": 3}),
                              ("low_stock_task", {"days": 1}), ("unpaid_reminder", {"other": 1}),
                              ("unpaid_reminder", {"min_days": True}), ("delete_all", {})):
        with pytest.raises(WorkflowRuleInvalid):
            validate_params(rule_type, params)
    with pytest.raises(ProposalRejected):
        validate_payload("set_workflow_rule", {"rule_type": "inactive_winback", "enabled": True,
                                               "params": {"days": 1}})


def test_run_turns_enabled_rules_into_proposals_only():
    store = MemoryWorkflows(enabled=RULES)
    proposals = MemoryProposals()
    result = run_workflows(authority(), wf_services(store, proposals), REF, store.list(authority()))
    by_rule = {r.rule_type: r for r in result.results}
    assert all(p.status == "pending" for p in result.proposals)
    low = by_rule["low_stock_task"]
    assert low.status == "proposed" and "2 low-stock variants (1 out of stock, 15 suggested units)" in low.message
    task = next(p for p in result.proposals if p.action_type == "create_task").payload
    assert task["title"].startswith("Restock review: 2 low-stock variants (BP-KUR-BLU-M, BP-TS-BLK-M)")
    assert task["priority"] == "high" and task["due_date"] == "2026-11-02"
    reminders = [p.payload for p in result.proposals if p.payload.get("kind") == "message"]
    assert len(reminders) == 2 and "Nupur Fashion House" in reminders[0]["body"]
    assert "BDT 1,500 is still due" in reminders[0]["body"] and "bKash" in reminders[0]["body"]
    winback = next(p.payload for p in result.proposals if p.payload.get("kind") == "campaign")
    assert "CUST-002, CUST-004" in winback["body"] and "[offer]" in winback["body"]


def test_settings_change_results_and_disabled_rules_do_not_run():
    store = MemoryWorkflows(enabled={"unpaid_reminder"})
    store.save(authority(), "unpaid_reminder", True, {"min_days": 7}, "c")
    result = run_workflows(authority(), wf_services(store), REF, store.list(authority()))
    assert [r.rule_type for r in result.results] == ["unpaid_reminder"]
    assert [p.payload["title"] for p in result.proposals] == ["Payment reminder: ORD-009 (CUST-007)"]


def test_open_restock_task_prevents_a_duplicate():
    store = MemoryWorkflows(enabled={"low_stock_task"})
    open_task = lambda _a: AttentionTaskSummary(tasks=[AttentionTask(  # noqa: E731
        task_key="AGT-1", title="Restock review: 2 low-stock variants", category="operations",
        priority="high", status="pending")])
    result = run_workflows(authority(), wf_services(store, tasks=open_task), REF, store.list(authority()))
    assert result.proposals == [] and result.results[0].status == "nothing_to_do"
    assert "AGT-1" in result.results[0].message


def test_rule_without_permission_is_skipped_not_fatal():
    def denied(*_):
        require_permission(authority(MerchantRole.VIEWER), Permission.FINANCE_SUMMARY_READ)

    store = MemoryWorkflows(enabled={"unpaid_reminder", "inactive_winback"})
    svc = replace(wf_services(store), unpaid_orders=denied)
    result = run_workflows(authority(), svc, REF, store.list(authority()))
    statuses = {r.rule_type: r.status for r in result.results}
    assert statuses == {"unpaid_reminder": "skipped", "inactive_winback": "proposed"}


def test_workflow_agent_proposes_and_runs_rules():
    store = MemoryWorkflows()
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_workflow_rule", {
            "rule_type": "unpaid_reminder", "enabled": True, "value": 7}),)),
        ModelReply(content="Proposed."),
    )
    reply = run("workflow", "Unpaid 7 din hole reminder rule chalu koro", model, wf_services(store))
    assert reply.proposals[0].payload == {"rule_type": "unpaid_reminder", "enabled": True,
                                          "params": {"min_days": 7}}
    assert store.rows["unpaid_reminder"]["enabled"] is False  # only after approval

    store = MemoryWorkflows(enabled={"low_stock_task", "inactive_winback"})
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "run_workflow_rules", {}),)),
        ModelReply(content="2 proposals ready."),
    )
    reply = run("workflow", "Run my workflows now", model, wf_services(store))
    assert len(reply.proposals) == 2 and store.runs


def client(store, role=MerchantRole.OWNER):
    proposals = MemoryProposals()
    return TestClient(create_app(
        AuthServices(Verifier(), lambda *_: authority(role)),
        agent_services=wf_services(store, proposals), agent_model=ScriptedModel(),
        proposal_store=proposals, run_limits=LIMITS, workflow_store=store,
    ))


def test_workflow_api():
    store = MemoryWorkflows()
    api = client(store)
    listed = api.get("/api/v1/workflows", headers=HEADERS).json()
    assert listed["can_manage"] is True and [r["enabled"] for r in listed["rules"]] == [False] * 3
    assert api.post("/api/v1/workflows/run", headers=HEADERS).json() == {"results": [], "proposals": []}
    saved = api.put("/api/v1/workflows/inactive_winback", headers=HEADERS,
                    json={"enabled": True, "params": {"days": 45}})
    assert saved.status_code == 200 and saved.json()["params"] == {"days": 45}
    assert api.put("/api/v1/workflows/inactive_winback", headers=HEADERS,
                   json={"enabled": True, "params": {"days": 2}}).status_code == 422
    assert api.put("/api/v1/workflows/nope", headers=HEADERS, json={"enabled": True}).status_code == 422
    ran = api.post("/api/v1/workflows/run", headers=HEADERS).json()
    assert ran["results"][0]["status"] == "proposed" and len(ran["proposals"]) == 1
    assert store.rows["inactive_winback"]["last_run_summary"].startswith("2 customers inactive")

    viewer = client(store, MerchantRole.VIEWER)
    assert viewer.put("/api/v1/workflows/inactive_winback", headers=HEADERS,
                      json={"enabled": False}).status_code in (403,)
    assert viewer.post("/api/v1/workflows/run", headers=HEADERS).status_code == 403
