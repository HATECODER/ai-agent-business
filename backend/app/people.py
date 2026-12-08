"""Employees, attendance, leave balances and the shop's HR policy text.

Owners and admins (``people.read``) see every employee. Anyone else sees only the
employee record linked to their own login. No salary, ID or bank data exists here.
Leave balances and attendance counts are the plain functions below.
"""

from collections.abc import Callable
from datetime import date, time
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.database import tenant_transaction

PEOPLE_PERMISSION = Permission.PEOPLE_READ
LEAVE_TYPES = ("annual", "sick", "unpaid")
ATTENDANCE_STATUSES = ("present", "late", "absent", "leave")


class PeopleUnavailable(RuntimeError):
    """People data could not be read."""


class Employee(BaseModel):
    employee_key: str
    name: str
    role_title: str
    phone: str
    joined_on: date
    annual_leave_days: int


class LeaveRecord(BaseModel):
    request_key: str
    employee_key: str
    leave_type: str
    start_date: date
    end_date: date
    days: int
    reason: str


class AttendanceRow(BaseModel):
    employee_key: str
    work_date: date
    status: str
    check_in: time | None


class PeopleData(BaseModel):
    employees: list[Employee]
    leave: list[LeaveRecord]
    attendance: list[AttendanceRow]


# (authority, attendance_from, attendance_to) -> employees, attendance in range, and approved
# leave from 1 January of attendance_to's year onwards.
PeopleReader = Callable[[TenantAuthority, date, date], PeopleData]
# Same, limited to the employee linked to the caller's own login; None if not linked.
OwnPeopleReader = Callable[[TenantAuthority, date, date], PeopleData | None]
PolicyReader = Callable[[TenantAuthority], str | None]


# ── arithmetic (pure) ───────────────────────────────────────────────────────

def leave_balance(employee: Employee, leave: list[LeaveRecord], year: int) -> dict:
    """Allowance and days used by type for approved leave starting in `year`."""
    used = {kind: 0 for kind in LEAVE_TYPES}
    for record in leave:
        if record.employee_key == employee.employee_key and record.start_date.year == year:
            used[record.leave_type] += record.days
    return {"employee_key": employee.employee_key, "name": employee.name, "year": year,
            "annual_allowance": employee.annual_leave_days, "annual_used": used["annual"],
            "annual_remaining": max(0, employee.annual_leave_days - used["annual"]),
            "sick_used": used["sick"], "unpaid_used": used["unpaid"]}


def upcoming_leave(leave: list[LeaveRecord], today: date) -> list[LeaveRecord]:
    return sorted((r for r in leave if r.end_date >= today), key=lambda r: (r.start_date, r.request_key))


def overlapping(leave: list[LeaveRecord], employee_key: str, start: date, end: date) -> list[LeaveRecord]:
    return [r for r in leave if r.employee_key == employee_key
            and r.start_date <= end and r.end_date >= start]


def attendance_counts(employees: list[Employee], rows: list[AttendanceRow]) -> list[dict]:
    result = []
    for employee in employees:
        mine = [r for r in rows if r.employee_key == employee.employee_key]
        counts = {status: sum(1 for r in mine if r.status == status) for status in ATTENDANCE_STATUSES}
        result.append({"employee_key": employee.employee_key, "name": employee.name, **counts,
                       "days_recorded": len(mine),
                       "late_dates": [r.work_date.isoformat() for r in mine if r.status == "late"],
                       "absent_dates": [r.work_date.isoformat() for r in mine if r.status == "absent"]})
    return result


# ── database readers ────────────────────────────────────────────────────────

def _load(engine: Engine, authority: TenantAuthority, start: date, end: date,
          own_only: bool) -> PeopleData | None:
    tenant = UUID(authority.tenant_id)
    where = "e.tenant_id = :t AND e.active" + (" AND e.membership_id = :m" if own_only else "")
    params = {"t": tenant, "m": UUID(authority.membership_id), "start": start, "end": end,
              "year_start": date(end.year, 1, 1)}
    try:
        with tenant_transaction(engine, authority) as connection:
            employees = connection.execute(text(
                "SELECT e.id, e.employee_key, e.name, e.role_title, e.phone, e.joined_on, "
                "e.annual_leave_days FROM employees e WHERE " + where  # nosec B608
                + " ORDER BY e.employee_key"), params).mappings().all()
            if own_only and not employees:
                return None
            params["ids"] = [r["id"] for r in employees]
            leave = connection.execute(text("""
                SELECT l.request_key, e.employee_key, l.leave_type, l.start_date, l.end_date,
                    l.days, l.reason
                FROM leave_requests l
                JOIN employees e ON e.tenant_id = l.tenant_id AND e.id = l.employee_id
                WHERE l.tenant_id = :t AND l.status = 'approved' AND l.end_date >= :year_start
                  AND l.employee_id = ANY(:ids)
                ORDER BY l.start_date, l.request_key
            """), params).mappings().all()
            attendance = connection.execute(text("""
                SELECT e.employee_key, a.work_date, a.status, a.check_in
                FROM attendance a
                JOIN employees e ON e.tenant_id = a.tenant_id AND e.id = a.employee_id
                WHERE a.tenant_id = :t AND a.work_date BETWEEN :start AND :end
                  AND a.employee_id = ANY(:ids)
                ORDER BY a.work_date, e.employee_key
            """), params).mappings().all()
    except (SQLAlchemyError, ValueError) as error:
        raise PeopleUnavailable("People data unavailable.") from error
    return PeopleData(
        employees=[Employee.model_validate({k: v for k, v in r.items() if k != "id"})
                   for r in employees],
        leave=[LeaveRecord.model_validate(dict(r)) for r in leave],
        attendance=[AttendanceRow.model_validate(dict(r)) for r in attendance])


def database_people_reader(engine: Engine) -> PeopleReader:
    def read(authority: TenantAuthority, start: date, end: date) -> PeopleData:
        require_permission(authority, PEOPLE_PERMISSION)
        return _load(engine, authority, start, end, own_only=False)

    return read


def database_own_people_reader(engine: Engine) -> OwnPeopleReader:
    def read(authority: TenantAuthority, start: date, end: date) -> PeopleData | None:
        require_permission(authority, Permission.COPILOT_USE)
        return _load(engine, authority, start, end, own_only=True)

    return read


def database_policy_reader(engine: Engine) -> PolicyReader:
    def read(authority: TenantAuthority) -> str | None:
        require_permission(authority, Permission.COPILOT_USE)
        try:
            with tenant_transaction(engine, authority) as connection:
                return connection.execute(
                    text("SELECT policy_text FROM hr_policies WHERE tenant_id = :t"),
                    {"t": UUID(authority.tenant_id)},
                ).scalar_one_or_none()
        except (SQLAlchemyError, ValueError) as error:
            raise PeopleUnavailable("HR policy unavailable.") from error

    return read
