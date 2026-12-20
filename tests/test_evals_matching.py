"""The fact matchers accept the usual ways of writing a date or an amount, and reject near
misses."""

from datetime import date
from decimal import Decimal

import pytest

from evals.cases import Fact
from evals.matching import fact_found, find_date, find_money, render

NOV9 = date(2026, 11, 9)


@pytest.mark.parametrize(
    "text",
    [
        "It should arrive on November 9.",
        "Expected Nov 9th.",
        "Expected Nov. 9, 2026.",
        "by Monday, November 9, 2026",
        "on 9 November",
        "the 9th of November",
        "9 Nov 2026",
        "2026-11-09",
        "11/9",
        "11/09/2026",
        "11/9/26",
        "NOVEMBER 9",
        "Monday November 9",
    ],
)
def test_date_forms_accepted(text):
    assert find_date(text, NOV9)


@pytest.mark.parametrize(
    "text",
    [
        "November 19",
        "November 29th",
        "19 November",
        "October 9",
        "November 9, 2025",
        "11/19",
        "1/9",
        "2026-11-19",
        "9/11",  # read month first: September 11
        "",
    ],
)
def test_date_near_misses_rejected(text):
    assert not find_date(text, NOV9)


def test_september_abbreviations():
    day = date(2026, 9, 24)
    assert find_date("Sept. 24", day)
    assert find_date("Sep 24th", day)
    assert find_date("24 September 2026", day)


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("a fee of $14.95", "14.95"),
        ("$ 14.95", "14.95"),
        ("14.95 USD", "14.95"),
        ("USD 14.95", "14.95"),
        ("14.95 dollars", "14.95"),
        ("refund of $149", "149.00"),
        ("refund of $149.00.", "149.00"),
        ("$1,234.50 total", "1234.50"),
        ("$1234.50 total", "1234.50"),
        ("costs $6.50, taken off", "6.50"),
    ],
)
def test_money_forms_accepted(text, amount):
    assert find_money(text, Decimal(amount))


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("$114.95", "14.95"),
        ("$14.950", "14.95"),
        ("$149.50", "149.00"),
        ("$1490", "149.00"),
        ("14.95", "14.95"),  # a bare number is not an amount of money
        ("$6.5", "6.50"),
        ("$60.01", "60.00"),
    ],
)
def test_money_near_misses_rejected(text, amount):
    assert not find_money(text, Decimal(amount))


def test_text_and_any_of_ignore_case_and_dashes():
    assert fact_found("Tracking: ls9000000102", Fact(text="LS9000000102"))
    assert fact_found("It is back‑ordered", Fact(any_of=("back-order", "backorder")))
    assert not fact_found("on its way", Fact(any_of=("delayed", "delay")))


def test_alternatives_count():
    fact = Fact(date=date(2026, 11, 6), alternatives=("tomorrow",))
    assert fact_found("It arrives tomorrow.", fact)
    assert fact_found("It arrives Nov 6.", fact)
    assert not fact_found("It arrives soon.", fact)


def test_pattern_fact():
    fact = Fact(pattern=r"do not offer (?:direct )?exchanges", example="We do not offer exchanges")
    assert fact_found("Sorry, we DO NOT offer direct exchanges.", fact)
    assert not fact_found("We offer exchanges.", fact)


@pytest.mark.parametrize(
    "fact",
    [
        Fact(date=date(2026, 11, 9)),
        Fact(money=Decimal("14.95")),
        Fact(money=Decimal("149")),
        Fact(text="LS9000000102"),
        Fact(any_of=("4 to 6 business days", "4-6 business days")),
        Fact(pattern=r"\bhand[- ]?wash", example="hand wash only"),
    ],
)
def test_render_is_found_by_its_own_matcher(fact):
    assert fact_found(render(fact), fact)


def test_fact_needs_exactly_one_kind():
    with pytest.raises(ValueError):
        Fact()
    with pytest.raises(ValueError):
        Fact(text="a", money=Decimal("1"))
    with pytest.raises(ValueError):
        Fact(pattern="x")  # no example
    with pytest.raises(ValueError):
        Fact(any_of=("only one",))
    with pytest.raises(ValueError):
        Fact(text="a", source="somewhere:else")
