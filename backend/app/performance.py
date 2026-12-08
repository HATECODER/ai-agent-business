"""Per-employee task facts: completed, on time, late, open and overdue.

Facts only. Rows come back in employee-key order, never sorted by any rate, and
nothing here scores, ranks or rates a person. A task belongs to an employee when its
assignee text matches the employee's name (case and spacing ignored); tasks assigned
to any other name are reported separately so nothing is silently dropped.
"""

from collections.abc import Callable
from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import TenantAuthority, require_permission
from backend.app.business_date import BUSINESS_TIMEZONE
from backend.app.database import tenant_transaction
from backend.app.people import PEOPLE_PERMISSION, AttendanceRow, Employee, attendance_counts

PERFORMANCE_PERMISSION = PEOPLE_PERMISSION
FACTS_RULE = ("Facts only, in employee order. Do not rank, rate, score or compare staff, do not "
              "call anyone better or worse, and do not suggest pay, bonus, warning or firing; the "
              "owner decides. on_time_rate_percent counts only completed tasks that had a due date.")


class PerformanceUnavailable(RuntimeError):
    """Task history could not be read."""


class TaskRecord(BaseModel):
    task_key: str
    title: str
    assignee: str
    status: str
    due_date: date | None
    completed_at: datetime | None


# (authority, start, end) -> every open assigned task plus assigned tasks completed in
# [start, end] by shop-local completion date.
TaskHistoryReader = Callable[[TenantAuthority, date, date], list[TaskRecord]]


def _name(value: str) -> str:
    return " ".join(value.split()).casefold()


def completed_on(task: TaskRecord) -> date | None:
    if task.completed_at is None:
        return None
    return task.completed_at.astimezone(BUSINESS_TIMEZONE).date()


def _counts(tasks: list[TaskRecord], start: date, end: date, today: date) -> dict:
    done = [t for t in tasks if t.status == "completed" and (d := completed_on(t)) and start <= d <= end]
    dated = [t for t in done if t.due_date is not None]
    late = [{"task_key": t.task_key, "title": t.title, "due_date": t.due_date.isoformat(),
             "completed_on": completed_on(t).isoformat(),
             "days_late": (completed_on(t) - t.due_date).days}
            for t in dated if completed_on(t) > t.due_date]
    on_time = len(dated) - len(late)
    open_tasks = sorted((t for t in tasks if t.status != "completed"),
                        key=lambda t: (t.due_date or date.max, t.task_key))
    overdue = {t.task_key for t in open_tasks if t.due_date is not None and t.due_date < today}
    return {
        "completed": len(done), "completed_with_due_date": len(dated), "on_time": on_time,
        "late": len(late), "completed_without_due_date": len(done) - len(dated),
        "on_time_rate_percent": round(100 * on_time / len(dated), 1) if dated else None,
        "late_tasks": late,
        "open": len(open_tasks), "overdue": len(overdue),
        "open_tasks": [{"task_key": t.task_key, "title": t.title, "status": t.status,
                        "due_date": t.due_date.isoformat() if t.due_date else None,
                        "days_overdue": (today - t.due_date).days if t.task_key in overdue else 0}
                       for t in open_tasks],
    }


def performance_facts(employees: list[Employee], tasks: list[TaskRecord],
                      attendance: list[AttendanceRow], start: date, end: date) -> dict:
    """Task and attendance facts per employee for [start, end]; `end` is today."""
    by_name = {_name(e.name): e.employee_key for e in employees}
    mine: dict[str, list[TaskRecord]] = {e.employee_key: [] for e in employees}
    others: dict[str, list[TaskRecord]] = {}
    for task in tasks:
        key = by_name.get(_name(task.assignee))
        if key:
            mine[key].append(task)
        else:
            others.setdefault(" ".join(task.assignee.split()), []).append(task)
    presence = {r["employee_key"]: r for r in attendance_counts(employees, attendance)}
    rows = []
    for employee in employees:
        seen = presence[employee.employee_key]
        rows.append({"employee_key": employee.employee_key, "name": employee.name,
                     "role_title": employee.role_title,
                     **_counts(mine[employee.employee_key], start, end, end),
                     "attendance": {k: seen[k] for k in
                                    ("days_recorded", "present", "late", "absent", "leave")}})
    other_rows = [{"assignee": name, **{k: v for k, v in _counts(items, start, end, end).items()
                                        if k in ("completed", "on_time", "late", "open", "overdue")}}
                  for name, items in sorted(others.items())]
    return {"from": start.isoformat(), "to": end.isoformat(), "employees": rows,
            "other_assignees": other_rows, "rule": FACTS_RULE}


def database_task_history_reader(engine: Engine) -> TaskHistoryReader:
    def read(authority: TenantAuthority, start: date, end: date) -> list[TaskRecord]:
        require_permission(authority, PERFORMANCE_PERMISSION)
        try:
            with tenant_transaction(engine, authority) as connection:
                rows = connection.execute(text("""
                    SELECT task_key, title, assignee, status, due_date, completed_at
                    FROM tasks
                    WHERE tenant_id = :t AND assignee IS NOT NULL
                      AND (status <> 'completed'
                           OR (completed_at AT TIME ZONE 'Asia/Dhaka')::date
                              BETWEEN :start AND :end)
                    ORDER BY task_key
                """), {"t": UUID(authority.tenant_id), "start": start, "end": end}).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise PerformanceUnavailable("Task history unavailable.") from error
        return [TaskRecord.model_validate(dict(r)) for r in rows]

    return read
