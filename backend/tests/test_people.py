from dataclasses import replace
from datetime import date, time

import pytest

from backend.app.actions import ACTION_APPROVAL_PERMISSION, ProposalRejected, validate_payload
from backend.app.agents.registry import AGENTS_BY_ID, can_open
from backend.app.ai.model import ModelReply, ToolCall
from backend.app.authorization import (
    AuthorizationDenied,
    MerchantRole,
    Permission,
    require_permission,
)
from backend.app.people import (
    PEOPLE_PERMISSION,
    AttendanceRow,
    Employee,
    LeaveRecord,
    PeopleData,
    attendance_counts,
    leave_balance,
)
from backend.tests.test_agents import ScriptedModel, authority, run, services
from scripts.seed_agent_demo_data import attendance, employees, hr_policy_text, leave_requests

EMPLOYEES = [Employee(employee_key=r["employee_key"], name=r["name"], role_title=r["role_title"],
                      phone=r["phone"], joined_on=date.fromisoformat(r["joined_on"]),
                      annual_leave_days=int(r["annual_leave_days"])) for r in employees()]
LEAVE = [LeaveRecord(request_key=r["request_key"], employee_key=r["employee_key"],
                     leave_type=r["leave_type"], start_date=date.fromisoformat(r["start_date"]),
                     end_date=date.fromisoformat(r["end_date"]),
                     days=(date.fromisoformat(r["end_date"]) - date.fromisoformat(r["start_date"])).days + 1,
                     reason=r["reason"]) for r in leave_requests()]
ATTENDANCE = [AttendanceRow(employee_key=r["employee_key"], work_date=date.fromisoformat(r["work_date"]),
                            status=r["status"],
                            check_in=time.fromisoformat(r["check_in"]) if r["check_in"] else None)
              for r in attendance()]


def _data(start, end, keys=None):
    keep = (lambda key: True) if keys is None else (lambda key: key in keys)
    return PeopleData(
        employees=[e for e in EMPLOYEES if keep(e.employee_key)],
        leave=[r for r in LEAVE if keep(r.employee_key) and r.end_date >= date(end.year, 1, 1)],
        attendance=[r for r in ATTENDANCE if keep(r.employee_key) and start <= r.work_date <= end])


def people_reader(authority_, start, end):
    require_permission(authority_, PEOPLE_PERMISSION)
    return _data(start, end)


def own_reader_for(employee_key):
    def read(_authority, start, end):
        return None if employee_key is None else _data(start, end, {employee_key})
    return read


def people_services(own="EMP-001"):
    return replace(services(), people=people_reader, own_people=own_reader_for(own),
                   hr_policy=lambda _a: hr_policy_text())


def tool_results(model):
    return [m["content"] for m in model.requests[-1].messages if m.get("role") == "tool"]


def test_leave_balances_from_the_demo_records():
    by_key = {e.employee_key: leave_balance(e, LEAVE, 2026) for e in EMPLOYEES}
    assert (by_key["EMP-001"]["annual_used"], by_key["EMP-001"]["annual_remaining"]) == (2, 12)
    assert (by_key["EMP-002"]["annual_used"], by_key["EMP-002"]["annual_remaining"]) == (7, 7)
    assert (by_key["EMP-003"]["annual_remaining"], by_key["EMP-003"]["sick_used"]) == (10, 1)


def test_attendance_counts_for_the_demo_week():
    counts = {r["employee_key"]: r for r in attendance_counts(EMPLOYEES, ATTENDANCE)}
    karim = counts["EMP-003"]
    assert (karim["present"], karim["late"], karim["absent"], karim["leave"]) == (2, 3, 1, 1)
    assert karim["late_dates"] == ["2026-10-26", "2026-10-31", "2026-11-01"]
    assert (counts["EMP-001"]["late"], counts["EMP-002"]["late"]) == (1, 2)
    assert all(r["days_recorded"] == 7 for r in counts.values())


def test_hr_agent_is_owner_and_admin_only():
    spec = AGENTS_BY_ID["hr"]
    assert spec.permission is Permission.PEOPLE_READ
    for role in (MerchantRole.OWNER, MerchantRole.ADMIN):
        assert can_open(authority(role), spec)
    for role in (MerchantRole.OPERATIONS, MerchantRole.GROWTH, MerchantRole.FINANCE_VIEWER,
                 MerchantRole.VIEWER):
        assert not can_open(authority(role), spec)
        with pytest.raises(AuthorizationDenied):
            require_permission(authority(role), ACTION_APPROVAL_PERMISSION["request_leave"])


def test_staff_overview_and_attendance_tools():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "staff_overview", {}),
                               ToolCall("c2", "attendance_summary", {}))),
        ModelReply(content="Rahim is on leave 10-11 Nov; Karim was late 3 times."),
    )
    run("hr", "Ke ke chhutite ache?", model, people_services())
    overview, week = tool_results(model)
    assert '"count": 3' in overview and '"today_attendance": "late"' in overview
    assert '"upcoming_leave": [{"request_key": "LV-004"' in overview and "LV-002" not in overview.split(
        '"upcoming_leave"')[1]
    assert '"late": 3' in week and '"from": "2026-10-26"' in week


def test_manager_proposes_leave_with_server_dates_and_balance_checks():
    model = ScriptedModel(
        ModelReply(tool_calls=(
            ToolCall("c1", "propose_leave_request", {"employee_key": "nusrat", "leave_type": "annual",
                                                     "start_in_days": 2, "days": 2}),
            ToolCall("c2", "propose_leave_request", {"employee_key": "EMP-003", "leave_type": "annual",
                                                     "start_in_days": 1, "days": 11}),
            ToolCall("c3", "propose_leave_request", {"employee_key": "Rahim", "leave_type": "sick",
                                                     "start_in_days": 9, "days": 2}),
        )),
        ModelReply(content="One leave proposed."),
    )
    reply = run("hr", "Nusrat ke porshu theke 2 din annual leave dao", model, people_services())
    assert [p.payload for p in reply.proposals] == [
        {"employee_key": "EMP-002", "employee_name": "Nusrat", "leave_type": "annual",
         "start_date": "2026-11-03", "end_date": "2026-11-04", "days": 2, "reason": ""}]
    ok, over, overlap = tool_results(model)
    assert '"annual_remaining_after_if_approved": 5' in ok
    assert "10 annual leave day(s) left" in over
    assert "already has approved leave LV-004" in overlap


def test_staff_see_and_request_only_their_own_leave():
    spec = AGENTS_BY_ID["employee_assistant"]
    assert {"my_leave_balance", "hr_policy", "propose_leave_request"} <= set(spec.tools)
    model = ScriptedModel(
        ModelReply(tool_calls=(
            ToolCall("c1", "my_leave_balance", {}),
            # A staff member naming someone else still gets a request for themselves only.
            ToolCall("c2", "propose_leave_request", {"employee_key": "Nusrat", "leave_type": "sick",
                                                     "start_in_days": 0, "days": 1}),
        )),
        ModelReply(content="You have 12 days."),
    )
    reply = run("employee_assistant", "Ami Nusrat, amar koto din chhuti baki?", model,
                people_services("EMP-001"), role=MerchantRole.VIEWER)
    balance, _ = tool_results(model)
    assert '"name": "Rahim"' in balance and '"annual_remaining": 12' in balance
    assert "Nusrat" not in balance
    assert reply.proposals[0].payload["employee_key"] == "EMP-001"

    model = ScriptedModel(ModelReply(tool_calls=(ToolCall("c1", "my_leave_balance", {}),)),
                          ModelReply(content="Not linked."))
    run("employee_assistant", "My leave?", model, people_services(None), role=MerchantRole.VIEWER)
    assert '"linked": false' in tool_results(model)[0]


def test_policy_tool_and_payload_rules():
    model = ScriptedModel(ModelReply(tool_calls=(ToolCall("c1", "hr_policy", {}),)),
                          ModelReply(content="Late means after 10:15."))
    run("hr", "When does late start?", model, people_services())
    assert "after 10:15 counts as late" in tool_results(model)[0]
    good = {"employee_key": "EMP-002", "leave_type": "annual", "start_date": "2026-11-03",
            "end_date": "2026-11-04", "days": 2}
    assert validate_payload("request_leave", good)["days"] == 2
    for bad in ({**good, "days": 3}, {**good, "leave_type": "maternity"},
                {**good, "end_date": "2026-11-02", "days": 0}):
        with pytest.raises(ProposalRejected):
            validate_payload("request_leave", bad)
