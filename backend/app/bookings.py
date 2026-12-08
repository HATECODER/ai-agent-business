"""Services and customer appointments.

Times, durations and free slots come from SQL and server arithmetic only; the
model never computes a date or a time. Appointments change only through an
approved proposal. BizPilot never messages the customer: reminders are drafts.
"""

import re
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import Permission, TenantAuthority, require_permission
from backend.app.business_date import BUSINESS_TIMEZONE
from backend.app.database import tenant_transaction

# Staff who can see tasks can see the booking calendar; approving a change needs
# the operations approval permission (see actions.ACTION_APPROVAL_PERMISSION).
BOOKINGS_PERMISSION = Permission.TASKS_READ
OPEN_TIME = time(10, 0)
CLOSE_TIME = time(20, 0)
SLOT_MINUTES = 30
HOURS_TEXT = "10:00-20:00 (Asia/Dhaka), every day"


class BookingsUnavailable(RuntimeError):
    """Service or appointment data could not be read."""


class Service(BaseModel):
    service_key: str
    name: str
    duration_minutes: int
    price_minor: int


class Appointment(BaseModel):
    appointment_key: str
    service_key: str
    service: str
    customer_key: str | None
    customer_name: str
    starts_at: datetime
    ends_at: datetime
    status: str
    note: str


class Schedule(BaseModel):
    services: list[Service]
    appointments: list[Appointment]


ScheduleReader = Callable[[TenantAuthority, date, date], Schedule]


# ── time arithmetic (pure) ──────────────────────────────────────────────────

_TIME = re.compile(r"^\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?\s*$", re.IGNORECASE)


def parse_time(value: str) -> time | None:
    """Read '15:30', '3:30 pm', '3pm' or '15' as a wall-clock time; None if unreadable."""
    match = _TIME.match(str(value or ""))
    if not match:
        return None
    hour, minute, half = int(match.group(1)), int(match.group(2) or 0), match.group(3)
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half.casefold() == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    return time(hour, minute)


def local_start(day: date, at: time) -> datetime:
    return datetime.combine(day, at, tzinfo=BUSINESS_TIMEZONE)


def within_hours(day: date, at: time, minutes: int) -> bool:
    start = local_start(day, at)
    return (at >= OPEN_TIME and at.minute % 15 == 0
            and start + timedelta(minutes=minutes) <= local_start(day, CLOSE_TIME))


def clashes(appointments: list[Appointment], start: datetime, end: datetime,
            ignore_key: str | None = None) -> list[Appointment]:
    """Booked appointments that overlap [start, end). One calendar for the shop."""
    return [a for a in appointments
            if a.status == "booked" and a.appointment_key != ignore_key
            and a.starts_at < end and a.ends_at > start]


def free_slots(appointments: list[Appointment], day: date, minutes: int,
               ignore_key: str | None = None) -> list[str]:
    """Start times (HH:MM, every 30 minutes) when a service of `minutes` fits that day."""
    slots, at = [], local_start(day, OPEN_TIME)
    close = local_start(day, CLOSE_TIME)
    while at + timedelta(minutes=minutes) <= close:
        if not clashes(appointments, at, at + timedelta(minutes=minutes), ignore_key):
            slots.append(at.strftime("%H:%M"))
        at += timedelta(minutes=SLOT_MINUTES)
    return slots


def local_view(appointment: Appointment) -> dict:
    start = appointment.starts_at.astimezone(BUSINESS_TIMEZONE)
    end = appointment.ends_at.astimezone(BUSINESS_TIMEZONE)
    return {"appointment_key": appointment.appointment_key, "date": start.date().isoformat(),
            "weekday": start.strftime("%A"), "time": start.strftime("%H:%M"),
            "end_time": end.strftime("%H:%M"), "service": appointment.service,
            "service_key": appointment.service_key, "customer": appointment.customer_name,
            "customer_key": appointment.customer_key, "status": appointment.status,
            "note": appointment.note}


# ── database reader ─────────────────────────────────────────────────────────

def database_schedule_reader(engine: Engine) -> ScheduleReader:
    def read(authority: TenantAuthority, start: date, end: date) -> Schedule:
        require_permission(authority, BOOKINGS_PERMISSION)
        tenant = UUID(authority.tenant_id)
        try:
            with tenant_transaction(engine, authority) as connection:
                services = connection.execute(
                    text("SELECT service_key, name, duration_minutes, price_minor FROM services "
                         "WHERE tenant_id = :t AND active ORDER BY service_key"),
                    {"t": tenant},
                ).mappings().all()
                appointments = connection.execute(
                    text("""
                        SELECT a.appointment_key, s.service_key, s.name AS service,
                            c.customer_key, a.customer_name, a.starts_at, a.ends_at,
                            a.status, a.note
                        FROM appointments a
                        JOIN services s ON s.tenant_id = a.tenant_id AND s.id = a.service_id
                        LEFT JOIN customers c
                            ON c.tenant_id = a.tenant_id AND c.id = a.customer_id
                        WHERE a.tenant_id = :t AND a.starts_at >= :start AND a.starts_at < :end
                        ORDER BY a.starts_at, a.appointment_key
                        LIMIT 200
                    """),
                    {"t": tenant, "start": local_start(start, time(0)),
                     "end": local_start(end + timedelta(days=1), time(0))},
                ).mappings().all()
        except (SQLAlchemyError, ValueError) as error:
            raise BookingsUnavailable("Booking data unavailable.") from error
        return Schedule(services=[Service.model_validate(dict(r)) for r in services],
                        appointments=[Appointment.model_validate(dict(r)) for r in appointments])

    return read
