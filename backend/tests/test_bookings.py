from dataclasses import replace
from datetime import date, time, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.app.actions import ProposalRejected, validate_payload
from backend.app.agents.registry import AGENTS_BY_ID, AgentStatus, can_open
from backend.app.ai.model import ModelReply, ToolCall
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole, require_permission
from backend.app.bookings import (
    BOOKINGS_PERMISSION,
    Appointment,
    Schedule,
    Service,
    free_slots,
    local_start,
    parse_time,
    within_hours,
)
from backend.app.main import create_app
from backend.tests.test_agents import HEADERS, LIMITS, ScriptedModel, Verifier, authority, run, services

# Mirrors demo_fixtures/november_v1 services.csv + appointments.csv (business date 2026-11-01).
SERVICES = [
    Service(service_key="SVC-001", name="Tailoring measurement", duration_minutes=30, price_minor=0),
    Service(service_key="SVC-002", name="Bridal fitting", duration_minutes=60, price_minor=150000),
    Service(service_key="SVC-003", name="Alteration pickup", duration_minutes=15, price_minor=0),
    Service(service_key="SVC-004", name="Saree draping consultation", duration_minutes=45,
            price_minor=80000),
]
_BY_KEY = {s.service_key: s for s in SERVICES}


def appt(key, day, hhmm, service, customer, status="booked", customer_key=None):
    start = local_start(date.fromisoformat(day), parse_time(hhmm))
    svc = _BY_KEY[service]
    return Appointment(appointment_key=key, service_key=service, service=svc.name,
                       customer_key=customer_key, customer_name=customer, starts_at=start,
                       ends_at=start + timedelta(minutes=svc.duration_minutes), status=status,
                       note="")


APPOINTMENTS = [
    appt("APT-001", "2026-11-01", "11:00", "SVC-001", "Customer Alpha", "completed", "CUST-001"),
    appt("APT-002", "2026-11-02", "11:00", "SVC-002", "Customer Bravo", customer_key="CUST-002"),
    appt("APT-003", "2026-11-02", "15:00", "SVC-001", "Walk-in customer (demo)"),
    appt("APT-007", "2026-11-02", "18:00", "SVC-004", "Customer Foxtrot", "cancelled", "CUST-006"),
    appt("APT-004", "2026-11-03", "12:00", "SVC-004", "Customer Delta", customer_key="CUST-004"),
    appt("APT-005", "2026-11-04", "17:00", "SVC-002", "Customer Echo", customer_key="CUST-005"),
]


def schedule_reader(authority_, start, end):
    require_permission(authority_, BOOKINGS_PERMISSION)
    first, last = local_start(start, time(0)), local_start(end + timedelta(days=1), time(0))
    return Schedule(services=SERVICES,
                    appointments=[a for a in APPOINTMENTS if first <= a.starts_at < last])


def booking_services(store=None):
    return replace(services(store), schedule=schedule_reader)


def tool_result(model, index=0):
    """The index-th tool reply the model received during the run."""
    return [m["content"] for m in model.requests[-1].messages if m.get("role") == "tool"][index]


# ── pure time arithmetic ────────────────────────────────────────────────────

def test_parse_time_reads_common_forms():
    assert parse_time("15:30") == time(15, 30)
    assert parse_time("3:30 pm") == time(15, 30)
    assert parse_time("3pm") == time(15, 0)
    assert parse_time("12 am") == time(0, 0)
    assert parse_time("11.15") == time(11, 15)
    for bad in ("", "25:00", "13pm", "noon", "10:75"):
        assert parse_time(bad) is None


def test_shop_hours_and_quarter_hours():
    day = date(2026, 11, 2)
    assert within_hours(day, time(10, 0), 60)
    assert within_hours(day, time(19, 0), 60)
    assert not within_hours(day, time(19, 30), 60)   # ends after 20:00
    assert not within_hours(day, time(9, 45), 30)    # before opening
    assert not within_hours(day, time(10, 10), 30)   # not a quarter hour


def test_free_slots_skip_booked_and_ignore_cancelled():
    day = date(2026, 11, 2)
    slots = free_slots(APPOINTMENTS, day, 60)
    # 11:00-12:00 bridal and 15:00-15:30 measurement block overlapping hour-long starts.
    assert {"10:30", "11:00", "11:30", "14:30", "15:00"}.isdisjoint(slots)
    assert slots[0] == "10:00" and slots[-1] == "19:00" and len(slots) == 14
    assert "18:00" in slots  # APT-007 at 18:00 is cancelled
    # Moving APT-002 itself: its own slot counts as free.
    assert "11:00" in free_slots(APPOINTMENTS, day, 60, ignore_key="APT-002")


# ── payloads ────────────────────────────────────────────────────────────────

BOOK = {"service_key": "SVC-002", "customer_name": "Customer Bravo", "customer_key": "CUST-002",
        "day": "2026-11-02", "start_time": "16:00", "duration_minutes": 60}


def test_booking_payload_rules():
    assert validate_payload("book_appointment", BOOK)["start_time"] == "16:00"
    for bad in ({**BOOK, "start_time": "19:30"}, {**BOOK, "start_time": "10:10"},
                {**BOOK, "start_time": "9:00"}, {**BOOK, "customer_name": " "},
                {**BOOK, "duration_minutes": 5}):
        with pytest.raises(ProposalRejected):
            validate_payload("book_appointment", bad)


def test_change_payload_rules():
    base = {"appointment_key": "APT-002", "starts_at_before": "2026-11-02T11:00:00+06:00",
            "duration_minutes": 60}
    assert validate_payload("change_appointment", {**base, "change": "cancel"})["change"] == "cancel"
    moved = validate_payload("change_appointment", {**base, "change": "reschedule",
                                                    "day": "2026-11-03", "start_time": "10:00"})
    assert moved["day"] == "2026-11-03"
    for bad in ({**base, "change": "cancel", "day": "2026-11-03", "start_time": "10:00"},
                {**base, "change": "reschedule"},
                {**base, "change": "reschedule", "day": "2026-11-03", "start_time": "19:30"},
                {**base, "change": "complete"}):
        with pytest.raises(ProposalRejected):
            validate_payload("change_appointment", bad)


# ── agent tools ─────────────────────────────────────────────────────────────

def test_appointment_agent_is_live_and_staff_can_see_the_calendar():
    spec = AGENTS_BY_ID["appointment"]
    assert spec.status is AgentStatus.LIVE and spec.uses_profile
    assert can_open(authority(MerchantRole.VIEWER), spec)
    assert not can_open(authority(MerchantRole.GROWTH), spec)


def test_schedule_counts_by_status_and_day():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "appointment_schedule", {}),)),
        ModelReply(content="4 booked."),
    )
    reply = run("appointment", "Ei shoptaher appointment?", model, booking_services())
    data = tool_result(model)
    assert '"booked_count": 4' in data
    assert '"2026-11-02": 2' in data and '"cancelled": 1' in data and '"completed": 1' in data
    assert reply.sources[0].value.startswith("Bookings: 4 booked")


def test_booking_checks_slot_and_offers_free_times():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "propose_booking", {
            "service": "bridal", "customer": "cust-002", "day_offset": 1, "time": "2:30 pm"}),)),
        ModelReply(tool_calls=(ToolCall("c2", "propose_booking", {
            "service": "bridal", "customer": "cust-002", "day_offset": 1, "time": "4pm"}),)),
        ModelReply(content="Proposed for 16:00."),
    )
    reply = run("appointment", "Kalke 2:30 e bridal fitting book koro", model, booking_services())
    first = tool_result(model)
    assert "already booked (APT-003)" in first and '"16:00"' in first
    assert len(reply.proposals) == 1
    payload = reply.proposals[0].payload
    assert payload == {"service_key": "SVC-002", "service_name": "Bridal fitting",
                       "customer_key": "CUST-002", "customer_name": "CUST-002",
                       "day": "2026-11-02", "start_time": "16:00", "duration_minutes": 60,
                       "note": ""}


def test_booking_rejects_bad_day_service_or_hours():
    for args, expected in (
        ({"service": "bridal", "customer": "Mitu", "day_offset": 99, "time": "11:00"},
         "Give day_offset and time"),
        ({"service": "haircut", "customer": "Mitu", "day_offset": 1, "time": "11:00"},
         "Name exactly one service"),
        ({"service": "SVC-002", "customer": "Mitu", "day_offset": 1, "time": "19:30"},
         "shop hours"),
    ):
        model = ScriptedModel(ModelReply(tool_calls=(ToolCall("c1", "propose_booking", args),)),
                              ModelReply(content="Could not book."))
        reply = run("appointment", "book", model, booking_services())
        assert reply.proposals == [] and expected in tool_result(model)


def test_reschedule_and_cancel_proposals():
    model = ScriptedModel(
        ModelReply(tool_calls=(
            ToolCall("c1", "propose_appointment_change", {
                "appointment_key": "apt-002", "change": "reschedule", "day_offset": 1,
                "time": "11:30"}),
            ToolCall("c2", "propose_appointment_change", {
                "appointment_key": "APT-005", "change": "cancel"}),
            ToolCall("c3", "propose_appointment_change", {
                "appointment_key": "APT-001", "change": "cancel"}),
        )),
        ModelReply(content="Two changes proposed."),
    )
    reply = run("appointment", "APT-002 ke 11:30 e niye jao, APT-005 cancel", model,
                booking_services())
    moved, cancelled = (p.payload for p in reply.proposals)
    assert moved["day"] == "2026-11-02" and moved["start_time"] == "11:30"
    assert moved["starts_at_before"].startswith("2026-11-02T") and moved["duration_minutes"] == 60
    assert cancelled["change"] == "cancel" and cancelled["day"] is None
    # APT-001 is in the past and completed: not offered for change.
    assert "booked_keys" in tool_result(model, 2)


def test_reminders_list_tomorrows_booked_appointments():
    model = ScriptedModel(
        ModelReply(tool_calls=(ToolCall("c1", "appointment_reminders", {}),)),
        ModelReply(content="2 reminders."),
    )
    run("appointment", "Kalker reminder", model, booking_services())
    data = tool_result(model)
    assert '"count": 2' in data and "APT-002" in data and "APT-003" in data
    assert "APT-007" not in data and "never sends" in data


# ── API ─────────────────────────────────────────────────────────────────────

def test_appointments_api_and_permissions():
    def api(role):
        return TestClient(create_app(AuthServices(Verifier(), lambda *_: authority(role)),
                                     agent_services=booking_services(),
                                     agent_model=ScriptedModel(), run_limits=LIMITS))

    view = api(MerchantRole.VIEWER).get("/api/v1/appointments?days=7", headers=HEADERS)
    assert view.status_code == 200
    body = view.json()
    assert body["reference_date"] == "2026-11-01" and len(body["services"]) == 4
    first = body["appointments"][0]
    assert first == {"appointment_key": "APT-001", "date": "2026-11-01", "weekday": "Sunday",
                     "time": "11:00", "end_time": "11:30", "service": "Tailoring measurement",
                     "service_key": "SVC-001", "customer": "Customer Alpha",
                     "customer_key": "CUST-001", "status": "completed", "note": ""}
    for role in (MerchantRole.GROWTH, MerchantRole.FINANCE_VIEWER):
        assert api(role).get("/api/v1/appointments", headers=HEADERS).status_code == 403
    assert api(MerchantRole.OWNER).get("/api/v1/appointments?days=99",
                                       headers=HEADERS).status_code == 422
