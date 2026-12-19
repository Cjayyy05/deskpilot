"""The shop's policy, knowledge base and calendar: they load, and they agree with each other."""

import re
from datetime import date

import pytest

from agent.domains.shop import catalog, clock
from agent.domains.shop.content import (
    KNOWLEDGE_BASE_DIR,
    load_knowledge_base,
    load_policy,
    parse_entries,
)


def dollars(cents: int) -> str:
    return f"${cents / 100:,.2f}"


@pytest.fixture(scope="module")
def policy() -> str:
    return load_policy()


@pytest.fixture(scope="module")
def faq_text() -> str:
    return (KNOWLEDGE_BASE_DIR / "faq.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def entries():
    return load_knowledge_base()


# --- Policy -----------------------------------------------------------------------------------


def test_policy_loads_with_every_section(policy):
    for heading in (
        "## 1. How our support works",
        "## 2. Identifying you and your order",
        "## 3. Shipping",
        "## 4. Returns",
        "## 5. Refunds",
        "## 6. Order changes and cancellations",
        "## 7. Warranty",
        "## 8. Order and shipment statuses",
        "## 9. Shop holidays",
        "## 10. Payment",
        "## 11. Your personal data",
    ):
        assert heading in policy


def test_policy_states_the_numbers_the_generator_uses(policy):
    for method in catalog.SHIPPING_METHODS.values():
        assert dollars(method.cost_cents) in policy
        assert method.carrier in policy
    assert dollars(catalog.FREE_STANDARD_SHIPPING_THRESHOLD_CENTS) in policy
    assert "4 to 6 business days" in policy
    assert "2 to 3 business days" in policy
    assert "| Overnight | 1 business day |" in policy
    assert "dispatch orders on the next business day" in policy
    assert f"{catalog.RETURN_WINDOW_DAYS} days after the delivery date" in policy
    assert dollars(catalog.RETURN_LABEL_FEE_CENTS) in policy
    assert f"within {catalog.RETURN_REFUND_BUSINESS_DAYS} business days after we receive" in policy
    assert (
        f"within {catalog.CANCELLATION_REFUND_BUSINESS_DAYS} business days of the cancellation"
        in policy
    )
    assert f"no new update for {catalog.LOST_AFTER_BUSINESS_DAYS} business days" in policy


def test_policy_warranty_table_matches_catalog(policy):
    rows = dict(re.findall(r"^\| ([^|]+?) \| (\d+) years? \|$", policy, flags=re.MULTILINE))
    expected = {p.name: str(p.warranty_months // 12) for p in catalog.PRODUCTS if p.warranty_months}
    assert rows == expected


def test_policy_names_the_final_sale_products(policy):
    for product in catalog.PRODUCTS:
        if product.final_sale:
            assert product.name in policy


def test_policy_says_a_human_does_money_and_changes(policy):
    assert "cannot change, cancel or refund an order" in policy
    assert "A support team member makes every change and cancellation" in policy
    assert "Refunds are issued by a member of the support team" in policy


def test_policy_holiday_dates_match_clock(policy):
    months = {
        "January": 1, "May": 5, "July": 7, "September": 9, "November": 11, "December": 12,
    }  # fmt: skip
    line = next(ln for ln in policy.splitlines() if ln.startswith("In 2026 these are"))
    pattern = r"(\d+) (" + "|".join(months) + ")"
    listed = {date(2026, months[m], int(d)) for d, m in re.findall(pattern, line)}
    assert listed == {h for h in clock.SHOP_HOLIDAYS if h.year == 2026}


# --- Knowledge base ---------------------------------------------------------------------------


def test_knowledge_base_loads(entries):
    faq = [e for e in entries if e.source == "faq.md"]
    products = [e for e in entries if e.source == "products.md"]
    assert 28 <= len(faq) <= 35
    assert len(products) == len(catalog.PRODUCTS)
    for entry in entries:
        assert entry.title
        assert len(entry.body) > 20, entry.entry_id


def test_knowledge_base_ids_are_unique(entries):
    ids = [e.entry_id for e in entries]
    assert len(ids) == len(set(ids))


def test_parse_entries_rejects_heading_without_id():
    with pytest.raises(ValueError):
        parse_entries("## A question\n\nAn answer.\n", "broken.md")


def test_products_page_matches_catalog(entries):
    by_id = {e.entry_id: e for e in entries}
    for product in catalog.PRODUCTS:
        entry = by_id[f"product-{product.sku}"]
        assert entry.title == product.name
        assert f"SKU {product.sku}." in entry.body
        assert f"Price: {dollars(product.price_cents)}" in entry.body
        assert f"Category: {product.category}." in entry.body
        if product.warranty_months:
            years = product.warranty_months // 12
            assert f"Warranty: {years} year{'s' if years > 1 else ''}." in entry.body
        else:
            assert "Warranty: none beyond the return window." in entry.body


def test_faq_amounts_and_durations_all_appear_in_policy(faq_text, policy):
    """A cheap guard against the FAQ contradicting the policy on a number."""
    for amount in set(re.findall(r"\$\d+\.\d\d", faq_text)):
        assert amount in policy, amount
    for phrase in set(re.findall(r"\b\d+ (?:business )?days?\b", faq_text)):
        assert phrase in policy, phrase
    for phrase in set(re.findall(r"\b\d+ years?\b", faq_text)):
        assert phrase in policy, phrase


# Questions a customer could reasonably ask that neither the policy nor the knowledge base
# answers, on purpose. The golden set uses them as "not in the knowledge base" cases, so the
# documents must stay silent on them.
UNANSWERED_KEYWORDS = {
    "gift cards": ["gift card"],
    "gift wrapping or gift messages": ["gift wrap", "gift message", "wrapping"],
    "price matching or price adjustments": ["price match", "price adjust", "goes on sale"],
    "discount codes, student or military discounts": ["discount", "coupon", "promo", "student"],
    "a loyalty or rewards program": ["loyalty", "reward", "points"],
    "a physical store or in-person pickup": ["pickup", "pick up", "showroom", "in person"],
    "bulk or corporate orders": ["bulk", "corporate", "wholesale"],
    "where products are made": ["made in", "manufactured in", "sourced from"],
    "headphone battery life": ["battery"],
    "duffel airline carry-on size": ["carry-on", "airline", "dimensions"],
    "lamp color temperature or brightness": ["kelvin", "lumen", "color temperature"],
    "keyboard switch type": ["switch"],
    "when out-of-stock products will be restocked": ["restock"],
}


@pytest.mark.parametrize("topic", sorted(UNANSWERED_KEYWORDS))
def test_deliberately_unanswered_topics_stay_unanswered(topic, policy, entries):
    text = (policy + "\n" + "\n".join(e.title + "\n" + e.body for e in entries)).lower()
    for keyword in UNANSWERED_KEYWORDS[topic]:
        assert keyword not in text, f"{topic}: found {keyword!r}"


# --- Calendar ---------------------------------------------------------------------------------


def test_shop_today_is_a_fixed_thursday():
    assert clock.SHOP_TODAY == date(2026, 11, 5)
    assert clock.SHOP_TODAY.weekday() == 3


def test_business_days_skip_weekends_and_holidays():
    # Friday 4 Sep 2026 + 1 business day skips the weekend and Labor Day (Mon 7 Sep).
    assert clock.add_business_days(date(2026, 9, 4), 1) == date(2026, 9, 8)
    assert clock.add_business_days(date(2026, 10, 30), 6) == date(2026, 11, 9)
    assert clock.add_business_days(date(2026, 10, 1), 0) == date(2026, 10, 1)
    assert clock.business_days_between(date(2026, 10, 16), date(2026, 11, 5)) == 14
    assert clock.business_days_between(date(2026, 11, 5), date(2026, 11, 5)) == 0


def test_shipping_cost_rule():
    assert catalog.shipping_cost_cents("standard", 5999) == 595
    assert catalog.shipping_cost_cents("standard", 6000) == 0
    assert catalog.shipping_cost_cents("express", 50000) == 1495
    assert catalog.shipping_cost_cents("overnight", 100) == 2995
