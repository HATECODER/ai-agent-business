"""One shared English / Bangla / Banglish detector for every BizPilot answer path."""

import re

# The taka sign (৳) is in the Bangla block but is used in English and Banglish too.
BANGLA_SCRIPT = re.compile(r"[ঀ-৲৴-৿]")

# Union of the prototype and November-demo word lists. Keep words that are
# unlikely to appear in plain English business questions.
BANGLISH_WORDS = frozenset({
    "ajke", "ajker", "ache", "ase", "amar", "apnar", "banaw", "banao", "bolo",
    "dekhao", "dhore", "din", "dorkar", "eder", "egular", "ekta", "emon",
    "gula", "gulo", "hobe", "jonno", "kara", "kemon", "kine", "koto", "kokhon",
    "kon", "koro", "korba", "korte", "koyta", "lagbe", "nai", "nei", "niche",
    "shoho", "soman", "vai", "bhai", "kal", "kalke", "aaj", "dao", "diye", "kake", "korbo",
})

LANGUAGES = ("English", "Bangla", "Banglish")


def detect_language(message: str) -> str:
    """Return ``English``, ``Bangla`` or ``Banglish`` for a user message."""
    if BANGLA_SCRIPT.search(message):
        return "Bangla"
    words = set(re.sub(r"[^a-z]+", " ", message.casefold()).split())
    return "Banglish" if words & BANGLISH_WORDS else "English"


def localized(language: str, english: str, bangla: str, banglish: str) -> str:
    return {"English": english, "Bangla": bangla, "Banglish": banglish}[language]


def language_instruction(language: str) -> str:
    return localized(
        language,
        "Language requirement for this turn: reply only in English. Do not use Bangla script.",
        "Language requirement for this turn: reply in Bangla script. Keep product names, "
        "SKUs, identifiers, and numbers unchanged.",
        "Language requirement for this turn: reply in natural Banglish using Latin script "
        "only. Do not use Bangla script.",
    )


def answer_language_matches(answer: str, language: str) -> bool:
    has_bangla = bool(BANGLA_SCRIPT.search(answer))
    return has_bangla if language == "Bangla" else not has_bangla
