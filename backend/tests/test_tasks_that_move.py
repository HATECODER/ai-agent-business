from dataclasses import replace
from datetime import date

import pytest

from backend.app.actions import ProposalRejected, validate_payload
from backend.app.ai.model import ModelReply, ToolCall
from backend.app.business_facts import AttentionTask, AttentionTaskSummary
from backend.tests.test_agents import REF, MemoryProposals, ScriptedModel, run, services

TASKS = [
    AttentionTask(task_key="TASK-001", title="Confirm dispatch list", category="operations",
                  priority="high", status="pending", assignee="Rahim", due_date=REF),
    AttentionTask(task_key="TASK-002", title="Review receivables", category="finance",
                  priority="high", status="in_progress", assignee="Nusrat",
                  due_date=date(2026, 10, 30)),
    AttentionTask(task_key="TASK-004", title="Review November content", category="growth",
                  priority="low", status="pending"),
]


def task_services(store=None):
    return replace(services(store), tasks=lambda _a: AttentionTaskSummary(tasks=TASKS))


def tool_result(model, index=1):
    return model.requests[index].messages[-1]["content"]


def test_update_payload_rules():
    assert validate_payload("update_task", {"task_key": "TASK-001", "change": "complete"})["change"] == "complete"
    clean = validate_payload("update_task", {"task_key": "TASK-003", "change": "reassign",
                                             "assignee": "  Nusrat \n Akter "})
    assert clean["assignee"] == "Nusrat Akter"
    assert validate_payload("update_task", {"task_key": "TASK-3", "change": "reschedule",
                                            "due_date": "2026-11-05"})["due_date"] == "2026-11-05"
    for bad in (
        {"task_key": "TASK-001", "change": "reassign"},
        {"task_key": "TASK-001", "change": "reschedule"},
        {"task_key": "TASK-001", "change": "complete", "assignee": "Rahim"},
        {"task_key": "TASK-001", "change": "delete"},
        {"task_key": "TASK-001; DROP", "change": "complete"},
    ):
        with pytest.raises(ProposalRejected):
            validate_payload("update_task", bad)


def test_pending_tasks_shows_overdue_first_and_filters_by_assignee():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "pending_tasks", {}),)),
        ModelReply(content="3 open tasks."),
    )
    reply = run("task_manager", "What tasks are open?", model, task_services())
    result = tool_result(model)
    assert '"overdue": 1' in result and '"due_today": 1' in result and '"unassigned": 1' in result
    assert result.index("TASK-002") < result.index("TASK-004")
    assert "overdue by 2 day(s)" in result and "due today" in result
    assert reply.sources[0].value == "Tasks: 3 open, 1 overdue"

    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "pending_tasks", {"assignee": "rahim"}),)),
        ModelReply(content="Rahim has 1 task."),
    )
    run("employee_assistant", "Ami Rahim, amar kaj ki?", model, task_services())
    result = tool_result(model)
    assert "TASK-001" in result and "TASK-002" not in result


def test_new_task_due_date_comes_from_business_date():
    store = MemoryProposals()
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_task", {
            "title": "Pack the Daraz orders", "assignee": "Rahim", "due_in_days": 1}),)),
        ModelReply(content="Proposed."),
    )
    reply = run("task_manager", "Add a task for Rahim tomorrow", model, task_services(store))
    payload = reply.proposals[0].payload
    assert payload["assignee"] == "Rahim" and payload["due_date"] == "2026-11-02"


def test_task_update_proposals_check_the_task_is_open():
    store = MemoryProposals()
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_task_update", {
            "task_key": "task-001", "change": "complete"}),)),
        ModelReply(content="Proposed."),
    )
    reply = run("task_manager", "TASK-001 done", model, task_services(store))
    assert reply.proposals[0].payload == {
        "task_key": "TASK-001", "change": "complete", "task_title": "Confirm dispatch list",
        "assignee": None, "due_date": None}

    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_task_update", {
            "task_key": "TASK-005", "change": "complete"}),)),
        ModelReply(content="TASK-005 is not open."),
    )
    reply = run("task_manager", "TASK-005 done", model, task_services(store))
    assert reply.proposals == [] and "open_task_keys" in tool_result(model)

    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_task_update", {
            "task_key": "TASK-004", "change": "reschedule", "due_in_days": 500}),)),
        ModelReply(content="Proposed."),
    )
    reply = run("task_manager", "Move TASK-004", model, task_services(store))
    assert reply.proposals[0].payload["due_date"] == "2027-01-30"  # capped at 90 days

    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_task_update", {
            "task_key": "TASK-004", "change": "reassign"}),)),
        ModelReply(content="Who should get it?"),
    )
    reply = run("task_manager", "Reassign TASK-004", model, task_services(store))
    assert reply.proposals == [] and "needs assignee" in tool_result(model)


def test_staff_assistant_can_propose_but_not_create_tasks():
    from backend.app.agents.registry import AGENTS_BY_ID

    tools = AGENTS_BY_ID["employee_assistant"].tools
    assert "propose_task_update" in tools and "propose_task" not in tools
