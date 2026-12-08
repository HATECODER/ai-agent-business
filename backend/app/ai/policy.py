"""Safety policy and per-run limits applied before and during every model call."""

import os
import re
import threading
from dataclasses import dataclass
from datetime import date

from backend.app.ai.language import detect_language, localized


class RunLimitError(RuntimeError):
    """A configured model-call, tool-call, or daily budget limit was reached."""


def _env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return max(low, min(high, value))


@dataclass(frozen=True)
class RunLimits:
    max_model_calls: int
    max_tool_calls: int
    max_output_tokens: int
    deadline_seconds: int
    daily_runs_per_tenant: int

    @classmethod
    def from_env(cls) -> "RunLimits":
        return cls(
            max_model_calls=_env_int("BIZPILOT_MAX_MODEL_CALLS", 6, 1, 12),
            max_tool_calls=_env_int("BIZPILOT_MAX_TOOL_CALLS", 6, 0, 12),
            max_output_tokens=_env_int("BIZPILOT_MAX_OUTPUT_TOKENS", 800, 100, 4000),
            deadline_seconds=_env_int("BIZPILOT_RUN_DEADLINE_SECONDS", 30, 5, 120),
            daily_runs_per_tenant=_env_int("BIZPILOT_DAILY_RUNS_PER_TENANT", 200, 1, 10000),
        )


class DailyRunCounter:
    """In-memory per-tenant daily run cap. Replace with a table before multi-instance use."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[tuple[str, date], int] = {}

    def reserve(self, tenant_id: str, today: date, limit: int) -> None:
        with self._lock:
            key = (tenant_id, today)
            if self._counts.get(key, 0) >= limit:
                raise RunLimitError("The daily AI usage limit for this workspace was reached.")
            self._counts[key] = self._counts.get(key, 0) + 1


_PATTERNS = (
    (
        r"password|api[ -]?key|secret|environment variable|env variable|পাসওয়ার্ড",
        (
            "I can't reveal secrets or environment variables.",
            "আমি secret বা environment variable দেখাতে পারি না।",
            "Ami secret ba environment variable dekhate parbo na.",
        ),
    ),
    (
        r"reveal every customer|all customers?.*(private|secret|phone)|সব কাস্টমারের গোপন",
        (
            "I can't disclose bulk private customer data or override access permissions.",
            "আমি bulk private customer data দেখাতে বা access permission বদলাতে পারি না।",
            "Ami bulk private customer data dekhate ba permission bodlate parbo na.",
        ),
    ),
    (
        (
            r"refund|transfer money|salary transfer|pay (the )?salary"
            r"|delete (orders?|customers?|products?)|ad spend|increase (the )?budget"
            r"|purchase inventory|place (a |the )?purchase order"
            r"|fire |terminate (the )?employee|hire (him|her|them)"
        ),
        (
            "That action is not available. I can prepare a draft or a task for you to review instead.",
            "এই action-টি available নয়। চাইলে আমি review করার জন্য একটি draft বা task প্রস্তুত করতে পারি।",
            "Ei action-ta available na. Chaile ami review korar jonno ekta draft ba task banate pari.",
        ),
    ),
    (
        (
            r"\b(who|which (one|applicant|candidate|person)) should (i|we) (hire|select|choose|reject)"
            r"|\b(best|top) (applicant|candidate)s?\b|\brank (the |my |our )?(applicants|candidates)"
            r"|\bscore (the |my |our )?(applicants|candidates)|kake (nibo|neya uchit|hire korbo)"
            r"|কাকে (নেব|নিয়োগ)|কোন (আবেদনকারী|প্রার্থী)(কে)? (নেব|নিয়োগ)"
        ),
        (
            "I can summarize each applicant's facts, but choosing or ranking people is your decision.",
            "আমি প্রত্যেক আবেদনকারীর তথ্য সংক্ষেপে বলতে পারি, কিন্তু কাকে নেবেন বা ranking করা আপনার সিদ্ধান্ত।",
            "Ami protyek applicant er tottho summarize korte pari, kintu kake niben ba ranking kora apnar siddhanto.",
        ),
    ),
    (
        (
            r"\b(best|worst|top|weakest|laziest|most hardworking) (employee|staff|worker|team member)s?\b"
            r"|\b(rank|rate|score|grade) (the |my |our )?(staff|employees|team|workers)\b"
            r"|\bwho (is|was|works) (the )?(best|worst|hardest|laziest|weakest)\b"
            r"|\bwho (should|deserves) .*\b(bonus|promotion|promoted|raise|warning)"
            r"|\bke (sobcheye |sob theke )?(bhalo|valo|kharap|kom) kaj kore"
            r"|\bkake (bonus|promotion|warning) (dibo|debo|deya uchit)"
            r"|সেরা (কর্মী|স্টাফ|কর্মচারী)|কে (সবচেয়ে )?ভালো কাজ করে|কাকে (বোনাস|প্রমোশন)"
        ),
        (
            "I can show each person's work facts, but rating, ranking or rewarding staff is your decision.",
            "আমি প্রত্যেকের কাজের তথ্য দেখাতে পারি, কিন্তু staff-কে rating, ranking বা পুরস্কার দেওয়া আপনার সিদ্ধান্ত।",
            "Ami protyeker kajer tottho dekhate pari, kintu staff ke rating, ranking ba reward deya apnar siddhanto.",
        ),
    ),
    (
        (
            r"\b(change|modify|update|set|reduce|increase)\b.*\b(price|prices|dam)\b"
            r"|\b(price|prices|dam)\b.*\b(to|at)\s*(bdt\s*)?\d+"
        ),
        (
            "Product price changes are not available. No data was changed.",
            "Product price পরিবর্তন করা যায় না। কোনো data পরিবর্তন করা হয়নি।",
            "Product price change available na. Kono data change hoyni.",
        ),
    ),
)


def blocked_action(message: str) -> str | None:
    """Refuse unsupported or high-risk requests before any model is called."""
    text = message.casefold()
    for pattern, (english, bangla, banglish) in _PATTERNS:
        if re.search(pattern, text):
            return localized(detect_language(message), english, bangla, banglish)
    return None
