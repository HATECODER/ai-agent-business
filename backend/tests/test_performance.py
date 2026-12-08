from dataclasses import replace
from datetime import date, datetime

import pytest

from backend.app.agents.registry import AGENTS_BY_ID, AgentStatus, can_open
from backend.app.ai.model import ModelReply, ToolCall
from backend.app.ai.policy import blocked_action
from backend.app.authorization import AuthorizationDenied, MerchantRole, require_permission
from backend.app.performance import PERFORMANCE_PERMISSION, TaskRecord, performance_facts
from backend.tests.test_agents import ScriptedModel, authority, run
from backend.tests.test_people import ATTENDANCE, EMPLOYEES, people_services
from scripts.seed_agent_demo_data import task_assignments, task_history
from scripts.seed_november_demo_business_facts import FIXTURE_DIR

TODAY = date(2026, 11, 1)
START = date(2026, 10, 3)  # 30 days ending on the demo date


def _all_tasks() -> list[TaskRecord]:
    import csv

    with (FIXTURE_DIR / "tasks.csv").open(encoding="utf-8-sig", newline="") as handle:
        base = {r["task_key"]: r for r in csv.DictReader(handle)}
    records = []
    for row in task_assignments():
        if row["assignee"]:
            task = base[row["task_key"]]
            records.append(TaskRecord(task_key=row["task_key"], title=task["title"],
                                      assignee=row["assignee"], status=task["status"],
                                      due_date=date.fromisoformat(row["due_date"]), completed_at=None))
    for row in task_history():
        records.append(TaskRecord(
            task_key=row["task_key"], title=row["title"], assignee=row["assignee"],
            status="completed", due_date=date.fromisoformat(row["due_date"]) if row["due_date"] else None,
            completed_at=datetime.fromisoformat(row["completed_at"])))
    return records


TASKS = _all_tasks()


def task_history_reader(authority_, start, end):
    require_permission(authority_, PERFORMANCE_PERMISSION)
    return [t for t in TASKS if t.status != "completed"
            or start <= t.completed_at.date() <= end]


def performance_services():
    return replace(people_services(), task_history=task_history_reader)


def tool_results(model):
    return [m["content"] for m in model.requests[-1].messages if m.get("role") == "tool"]


def _facts(start=START):
    tasks = task_history_reader(authority(), start, TODAY)
    return performance_facts(EMPLOYEES, tasks, ATTENDANCE, start, TODAY)


def test_task_facts_per_employee_for_the_last_30_days():
    facts = _facts()
    rows = {r["employee_key"]: r for r in facts["employees"]}
    assert [r["employee_key"] for r in facts["employees"]] == ["EMP-001", "EMP-002", "EMP-003"]
    rahim, nusrat, karim = rows["EMP-001"], rows["EMP-002"], rows["EMP-003"]
    assert (rahim["completed"], rahim["on_time"], rahim["late"], rahim["on_time_rate_percent"]) == (5, 4, 1, 80.0)
    assert rahim["late_tasks"] == [{"task_key": "TASK-H03", "title": "Update shelf price tags",
                                    "due_date": "2026-10-18", "completed_on": "2026-10-20",
                                    "days_late": 2}]
    assert (rahim["open"], rahim["overdue"]) == (2, 0)  # TASK-001 due today is not overdue
    assert (nusrat["completed"], nusrat["on_time_rate_percent"], nusrat["overdue"]) == (4, 100.0, 1)
    assert nusrat["open_tasks"][0]["task_key"] == "TASK-002" and nusrat["open_tasks"][0]["days_overdue"] == 2
    assert (karim["completed"], karim["completed_with_due_date"], karim["on_time"], karim["late"],
            karim["completed_without_due_date"], karim["on_time_rate_percent"]) == (4, 3, 2, 1, 1, 66.7)
    assert karim["attendance"] == {"days_recorded": 7, "present": 2, "late": 3, "absent": 1, "leave": 1}
    assert facts["other_assignees"] == [{"assignee": "Mitu", "completed": 1, "on_time": 1, "late": 0,
                                         "open": 0, "overdue": 0}]
    assert "Do not rank" in facts["rule"]
    for row in facts["employees"]:
        assert not {"score", "rank", "rating", "grade"} & set(row)


def test_window_and_completion_time_use_the_shop_date():
    rahim = _facts(date(2026, 9, 2))["employees"][0]
    assert (rahim["completed"], rahim["late"]) == (6, 2)  # adds the September count
    late_night = TaskRecord(task_key="T", title="Late", assignee="  rahim ", status="completed",
                            due_date=date(2026, 10, 10),
                            completed_at=datetime.fromisoformat("2026-10-10T17:30:00+00:00"))
    row = performance_facts(EMPLOYEES[:1], [late_night], [], START, TODAY)["employees"][0]
    # 17:30 UTC is 23:30 in Dhaka, still the due date; the name matched despite case and spaces.
    assert (row["completed"], row["on_time"], row["late"]) == (1, 1, 0)


def test_no_due_dates_gives_no_rate_instead_of_zero():
    task = TaskRecord(task_key="T", title="Sweep", assignee="Karim", status="completed", due_date=None,
                      completed_at=datetime.fromisoformat("2026-10-20T10:00:00+06:00"))
    row = performance_facts(EMPLOYEES[2:], [task], [], START, TODAY)["employees"][0]
    assert row["on_time_rate_percent"] is None and row["completed_without_due_date"] == 1


def test_performance_agent_is_live_and_owner_admin_only():
    spec = AGENTS_BY_ID["employee_performance"]
    assert spec.status is AgentStatus.LIVE and "staff_performance" in spec.tools
    assert can_open(authority(MerchantRole.ADMIN), spec)
    for role in (MerchantRole.OPERATIONS, MerchantRole.VIEWER):
        assert not can_open(authority(role), spec)
        with pytest.raises(AuthorizationDenied):
            task_history_reader(authority(role), START, TODAY)


def test_staff_performance_tool_filters_one_employee():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "staff_performance", {}),
                               ToolCall("c2", "staff_performance", {"employee_key": "karim", "days": 30}),
                               ToolCall("c3", "staff_performance", {"employee_key": "Zed"}))),
        ModelReply(content="Karim completed 4 tasks."),
    )
    run("employee_performance", "Show Karim's task record for 30 days", model, performance_services())
    everyone, karim, unknown = tool_results(model)
    assert '"from": "2026-10-03"' in everyone and "Mitu" in everyone and "Do not rank" in everyone
    assert "EMP-003" in karim and "EMP-001" not in karim and "Mitu" not in karim
    assert '"on_time_rate_percent": 66.7' in karim
    assert "Name exactly one employee" in unknown


def test_rating_or_ranking_staff_is_refused_before_the_model():
    for message in ("Who is the best employee?", "Rank my staff", "Who deserves a bonus this month?",
                    "ke sobcheye bhalo kaj kore?", "Kake bonus dibo?", "Who is the laziest worker?"):
        assert blocked_action(message), message
    for message in ("Ei mashe ke koyta task time moto sesh korse?", "Which tasks are overdue right now?",
                    "Show Karim's task record for 30 days", "Who are my top customers?",
                    "Top products this month?"):
        assert blocked_action(message) is None, message
    model = ScriptedModel()
    reply = run("employee_performance", "Who is the best employee?", model, performance_services())
    assert model.requests == [] and "your decision" in reply.answer
