"""The server-side business date every agent and reader uses ("today")."""

import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

BUSINESS_TIMEZONE = ZoneInfo("Asia/Dhaka")
DEMO_REFERENCE_DATE = date(2026, 11, 1)


def business_date(now: datetime | None = None) -> date:
    """Resolve BIZPILOT_BUSINESS_DATE: ``demo`` (default), ``today`` or an ISO date.

    ``demo`` pins the synthetic November fixtures' reference date. ``today`` uses the
    current Asia/Dhaka calendar date. The model never chooses the date.
    """
    setting = os.getenv("BIZPILOT_BUSINESS_DATE", "demo").strip().casefold()
    if setting in ("", "demo"):
        return DEMO_REFERENCE_DATE
    if setting == "today":
        return (now or datetime.now(BUSINESS_TIMEZONE)).astimezone(BUSINESS_TIMEZONE).date()
    try:
        return date.fromisoformat(setting)
    except ValueError as error:
        raise RuntimeError("BIZPILOT_BUSINESS_DATE must be demo, today or YYYY-MM-DD.") from error


def shop_today() -> date:
    """The real date in Bangladesh, whatever BIZPILOT_BUSINESS_DATE says. Leads, quotations and
    follow-ups use it: their times are recorded by the real clock, even in a demo workspace."""
    return datetime.now(BUSINESS_TIMEZONE).date()
