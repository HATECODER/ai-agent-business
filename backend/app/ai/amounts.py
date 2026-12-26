"""Check that every number an agent states was returned by a tool.

Used where a wrong price would reach a customer: the public chat and follow-up drafts.
"""

import re
from decimal import Decimal

_BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_CURRENCY = r"(?:৳|\bbdt\b|\btk\b\.?|\btaka\b|টাকা)"
_SCALE = r"(?:hundred|thousand|lakh|hazar|shoto|sho|\bk\b|শত|শো|শ|হাজার|লাখ)"
_MONEY = re.compile(rf"{_CURRENCY}\s*({_NUMBER})|({_NUMBER})\s*(?:/-|{_CURRENCY}|{_SCALE})|({_NUMBER})\s*%")
# "five hundred taka": an amount in words cannot be checked against a tool result.
_IN_WORDS = re.compile(rf"(?:^|[^\d\s])\s*{_SCALE}\s*{_CURRENCY}")


def _value(number: str) -> Decimal:
    return Decimal(number.replace(",", ""))


def _plain(text: str) -> str:
    return text.translate(_BANGLA_DIGITS).casefold()


def numbers(text: str) -> set[Decimal]:
    return {_value(n) for n in re.findall(_NUMBER, _plain(text))}


def unsupported_amounts(answer: str, tool_outputs: list[str]) -> set[str]:
    """Money amounts and percentages in the answer that no tool returned this turn."""
    text = _plain(answer)
    known = numbers(" ".join(tool_outputs))
    found = {next(g for g in m.groups() if g) for m in _MONEY.finditer(text)}
    return {n for n in found if _value(n) not in known} | set(_IN_WORDS.findall(text))


def unsupported_numbers(answer: str, tool_outputs: list[str], customer_text: str) -> set[str]:
    """Stricter: a bare number of two or more digits must come from a tool or from what the
    customer wrote. An amount of money never counts as supported by the customer's words."""
    bad = unsupported_amounts(answer, tool_outputs)
    known = numbers(" ".join(tool_outputs)) | numbers(customer_text)
    for number in re.findall(_NUMBER, _plain(answer)):
        if len(number) > 1 and _value(number) not in known:
            bad.add(number)
    return bad
