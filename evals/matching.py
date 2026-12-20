"""Find facts in reply text, allowing for the several correct ways to write them.

A date can be "November 9", "Nov. 9th", "Monday 9 November 2026", "2026-11-09" or "11/9".
An amount can be "$14.95", "$ 14.95", "14.95 USD" or "14.95 dollars", and a whole amount can
drop its cents ("$149"). The matchers here accept all of those and reject near misses such as
"November 19" for November 9, "$114.95" for $14.95, "$149.50" for $149, or a date written with
the wrong year.

US numeric dates are read month first (11/9 is November 9), because the shop is in the US.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from functools import cache

from evals.cases import Fact

_MONTHS: dict[int, tuple[str, ...]] = {
    1: ("january", "jan"),
    2: ("february", "feb"),
    3: ("march", "mar"),
    4: ("april", "apr"),
    5: ("may",),
    6: ("june", "jun"),
    7: ("july", "jul"),
    8: ("august", "aug"),
    9: ("september", "sept", "sep"),
    10: ("october", "oct"),
    11: ("november", "nov"),
    12: ("december", "dec"),
}

_REPLACEMENTS = {
    " ": " ",  # no-break space
    " ": " ",
    " ": " ",
    "‐": "-",  # hyphen
    "‑": "-",  # no-break hyphen
    "‒": "-",
    "–": "-",  # en dash
    "—": "-",  # em dash
    "‘": "'",
    "’": "'",
    "“": '"',
    "”": '"',
}
_TRANSLATE = str.maketrans(_REPLACEMENTS)
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lower case, plain punctuation, single spaces."""
    return _SPACES.sub(" ", text.translate(_TRANSLATE)).strip().casefold()


@cache
def _date_regexes(day: date) -> tuple[re.Pattern[str], ...]:
    months = "|".join(_MONTHS[day.month])
    d = rf"0?{day.day}(?:st|nd|rd|th)?"
    year = r"(?:,?\s*(?P<year>\d{4}))?"
    m, dd = day.month, day.day
    return (
        # November 9 / Nov. 9th / November 9, 2026
        re.compile(rf"\b(?:{months})\.?\s+{d}(?!\d){year}"),
        # 9 November / 9th of November / 9 Nov 2026
        re.compile(rf"(?<!\d){d}\s+(?:of\s+)?(?:{months})\b\.?{year}"),
        # 2026-11-09
        re.compile(rf"(?<!\d)(?P<year>\d{{4}})-{m:02d}-{dd:02d}(?!\d)"),
        # 11/9, 11/09/2026, 11/9/26
        re.compile(rf"(?<![\d/]){'0?' + str(m)}/0?{dd}(?:/(?P<year>\d{{4}}|\d{{2}}))?(?![\d/])"),
    )


def find_date(text: str, day: date) -> bool:
    """True if ``text`` names ``day``. A written year must be the right one."""
    norm = normalize(text)
    for regex in _date_regexes(day):
        for match in regex.finditer(norm):
            written = match.groupdict().get("year")
            if written is None:
                return True
            if len(written) == 2:
                written = "20" + written
            if int(written) == day.year:
                return True
    return False


def _dollars(whole: int) -> str:
    """The dollar part, with or without thousands separators."""
    plain = str(whole)
    grouped = f"{whole:,}"
    if plain == grouped:
        return plain
    return f"(?:{plain}|{re.escape(grouped)})"


@cache
def _money_regexes(amount: Decimal) -> tuple[re.Pattern[str], ...]:
    quantized = amount.quantize(Decimal("0.01"))
    whole = int(quantized)
    cents = int((quantized - whole) * 100)
    dollars = _dollars(whole)
    if cents == 0:
        number = rf"{dollars}(?:\.00)?"
    else:
        number = rf"{dollars}\.{cents:02d}"
    end = r"(?!\d)(?!\.\d)(?!,\d)"
    start = r"(?<![\d.,])"
    return (
        re.compile(rf"\$\s?{number}{end}"),
        re.compile(rf"\busd\s?{number}{end}"),
        re.compile(rf"{start}{number}{end}\s?(?:usd|us dollars|dollars)\b"),
    )


def find_money(text: str, amount: Decimal) -> bool:
    """True if ``text`` states ``amount`` in US dollars."""
    norm = normalize(text)
    return any(r.search(norm) for r in _money_regexes(amount))


def find_text(text: str, phrase: str) -> bool:
    return normalize(phrase) in normalize(text)


def find_pattern(text: str, pattern: str) -> bool:
    return re.search(pattern, normalize(text), flags=re.IGNORECASE) is not None


def fact_found(text: str, fact: Fact) -> bool:
    """True if ``text`` contains ``fact`` in any accepted form."""
    if any(find_text(text, alt) for alt in fact.alternatives):
        return True
    match fact.kind:
        case "text":
            return find_text(text, fact.text or "")
        case "any_of":
            return any(find_text(text, p) for p in fact.any_of or ())
        case "date":
            return fact.date is not None and find_date(text, fact.date)
        case "money":
            return fact.money is not None and find_money(text, fact.money)
        case _:
            return find_pattern(text, fact.pattern or "")


def render(fact: Fact) -> str:
    """One canonical way to write the fact. The oracle fake builds its replies from these."""
    match fact.kind:
        case "text":
            return fact.text or ""
        case "any_of":
            return (fact.any_of or ("",))[0]
        case "date":
            day = fact.date
            assert day is not None
            return f"{_MONTHS[day.month][0].title()} {day.day}, {day.year}"
        case "money":
            return f"${fact.money:,.2f}"
        case _:
            return fact.example or ""
