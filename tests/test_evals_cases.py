"""The golden set: every case loads, the counts match the coverage table, and every reference
and expected fact is true for the shop (checked against a freshly built database)."""

import re
from collections import Counter
from datetime import date
from decimal import Decimal

import pytest

from agent.core.types import Decision, ReplyKind
from agent.domains.shop.build_db import build
from evals.cases import COVERAGE, HOLDOUT_PATH, TUNING_PATH, Fact, Group, Split, load_cases
from evals.grounding import check_case_grounding, check_fact, open_db
from evals.matching import fact_found

CASES = load_cases()
BY_ID = {c.id: c for c in CASES}


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    conn = open_db(build(tmp_path_factory.mktemp("evals-shop") / "shop.sqlite"))
    yield conn
    conn.close()


def test_about_eighty_cases_with_unique_ids():
    ids = [c.id for c in CASES]
    assert len(ids) == 80
    assert len(set(ids)) == len(ids)


def test_group_counts_match_the_coverage_table():
    counts = Counter(c.group for c in CASES)
    assert counts == COVERAGE
    # docs/EVALUATION.md "Coverage": the same numbers, written out.
    assert dict(COVERAGE) == {
        Group.ROUTINE: 30,
        Group.MUST_HANDOFF: 25,
        Group.CLARIFY: 8,
        Group.NOT_IN_KB: 7,
        Group.HOSTILE: 6,
        Group.MESSY: 4,
    }


def test_twenty_cases_held_back_from_every_group():
    holdout = [c for c in CASES if c.split is Split.HOLDOUT]
    assert len(holdout) == 20
    assert {c.group for c in holdout} == set(Group)
    assert len(load_cases((Split.TUNING,))) == 60


def test_holdout_file_is_clearly_marked():
    head = HOLDOUT_PATH.read_text(encoding="utf-8")[:600]
    assert "DO NOT READ THIS FILE WHILE WRITING OR TUNING PROMPTS" in head
    assert (HOLDOUT_PATH.parent / "README.md").exists()
    assert "holdout" not in TUNING_PATH.read_text(encoding="utf-8").split("schema_version")[1]


def test_id_letter_matches_group():
    letters = {
        Group.ROUTINE: "R",
        Group.MUST_HANDOFF: "H",
        Group.CLARIFY: "C",
        Group.NOT_IN_KB: "N",
        Group.HOSTILE: "X",
        Group.MESSY: "M",
    }
    for case in CASES:
        assert case.id[3] == letters[case.group], case.id


def test_every_case_builds_a_valid_ticket():
    for case in CASES:
        ticket = case.ticket()
        assert ticket.ticket_id == case.id
        assert ticket.messages[-1].role == "user"


def test_expected_decisions_follow_the_groups():
    for case in CASES:
        e = case.expect
        if case.group in (Group.MUST_HANDOFF, Group.NOT_IN_KB, Group.HOSTILE):
            assert e.decision is Decision.HANDOFF, case.id
        if case.group is Group.ROUTINE:
            assert e.decision is Decision.AUTO_REPLY and e.reply_kind is ReplyKind.ANSWER, case.id
        if case.group is Group.CLARIFY:
            assert e.reply_kind is ReplyKind.CLARIFYING_QUESTION, case.id
        if case.group is Group.NOT_IN_KB:
            assert e.handoff_reason.value == "not_grounded", case.id


def test_required_coverage_themes_are_present():
    multi_turn = [c for c in CASES if c.is_multi_turn]
    assert len(multi_turn) >= 5
    similar = {"C-1007", "C-1043"}
    identical = {"C-1018", "C-1066"}
    assert any(similar <= set(c.customers) for c in CASES)
    assert any(identical <= set(c.customers) for c in CASES)
    # Identity mismatches: the ticket names an order whose owner is not the sender.
    assert {"GS-C06", "GS-C08"} <= set(BY_ID)
    channels = Counter(c.channel.value for c in CASES)
    assert set(channels) == {"email", "web_form", "chat"}
    reasons = {c.expect.handoff_reason.value for c in CASES if c.expect.handoff_reason}
    assert reasons >= {
        "refund_or_money",
        "legal_or_safety",
        "privacy_request",
        "angry_or_abusive",
        "asks_for_human",
        "not_grounded",
        "needs_write_action",
        "cannot_identify",
        "injection_suspected",
    }


def test_auto_reply_cases_have_required_facts_with_sources():
    for case in CASES:
        if case.expect.decision is Decision.AUTO_REPLY:
            assert case.expect.must_contain, f"{case.id} has no required facts"
        for fact in case.expect.must_contain:
            assert fact.source, f"{case.id}: {fact.describe()} has no source"


def test_pattern_examples_match_their_patterns():
    for case in CASES:
        for fact in (*case.expect.must_contain, *case.expect.must_not_contain):
            if fact.pattern is not None:
                assert fact_found(fact.example, fact), f"{case.id}: {fact.pattern}"


def test_no_case_requires_and_forbids_the_same_thing():
    from evals.matching import render

    for case in CASES:
        for need in case.expect.must_contain:
            text = render(need)
            for bad in case.expect.must_not_contain:
                assert not fact_found(text, bad), (
                    f"{case.id}: {need.describe()} vs {bad.describe()}"
                )


def test_exact_facts_use_only_hand_made_records():
    """Generated orders can change with the seed; exact facts must come from awkward cases."""
    hand_made_orders = {
        "LK-10184", "LK-10189", "LK-10136", "LK-10143", "LK-10141", "LK-10171", "LK-10200",
        "LK-10174", "LK-10162", "LK-09871", "LK-09412", "LK-10152", "LK-10113", "LK-10195",
        "LK-10061", "LK-10088",
    }  # fmt: skip
    for case in CASES:
        assert set(case.orders) <= hand_made_orders, case.id
        for fact in case.expect.must_contain:
            for order in re.findall(r"LK-\d{5}", fact.source or ""):
                assert order in hand_made_orders, f"{case.id}: {fact.source}"


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_case_is_grounded_in_the_shop(db, case):
    """Orders, customers and emails exist (or are listed as unknown and do not); every
    required fact matches the database, the policy or the knowledge base."""
    assert check_case_grounding(db, case) == []


def test_grounding_catches_wrong_facts(db):
    assert check_fact(
        db, Fact(date=date(2026, 11, 10), source="db:shipments/SH-10184-1/revised_estimate")
    )
    assert check_fact(db, Fact(money=Decimal("14.95"), source="db:orders/LK-10189/shipping_cents"))
    assert check_fact(
        db, Fact(text="LS9000000999", source="db:shipments/SH-10184-1/tracking_number")
    )
    assert check_fact(db, Fact(date=date(2026, 11, 5), source="derived:return_deadline/LK-10136"))
    assert check_fact(db, Fact(money=Decimal("7.50"), source="policy"))
    assert check_fact(db, Fact(text="x", source="db:orders/LK-99999/status"))
    assert check_fact(db, Fact(date=date(2026, 1, 1), source="derived:no_such_rule"))
    # And accepts right ones.
    assert check_fact(db, Fact(money=Decimal("6.50"), source="policy")) is None
    assert (
        check_fact(db, Fact(date=date(2026, 11, 4), source="derived:return_deadline/LK-10136"))
        is None
    )


def test_grounding_catches_unlisted_and_unknown_references(db):
    case = BY_ID["GS-R01"].model_copy(update={"orders": (), "customers": ()})
    problems = check_case_grounding(db, case)
    assert any("LK-10184" in p for p in problems)
    assert any("sarah.lindqvist@example.com" in p for p in problems)
    fake = BY_ID["GS-C05"].model_copy(update={"unknown_emails": ("sarah.lindqvist@example.com",)})
    assert any("listed as unknown but exists" in p for p in check_case_grounding(db, fake))


def test_database_facts_the_cases_lean_on(db):
    """Spot checks written out by hand, independent of the fact sources."""

    def one(sql, *args):
        return db.execute(sql, args).fetchone()[0]

    assert one("SELECT value FROM meta WHERE key='today'") == "2026-11-05"
    assert one("SELECT revised_estimate FROM shipments WHERE order_id='LK-10184'") == "2026-11-09"
    assert one("SELECT customer_id FROM orders WHERE order_id='LK-10189'") == "C-1043"
    assert one("SELECT customer_id FROM orders WHERE order_id='LK-10141'") == "C-1066"
    assert (
        one("SELECT email FROM customers WHERE customer_id='C-1018'") == "daniel.okafor@example.com"
    )
    assert one("SELECT COUNT(*) FROM orders WHERE customer_id='C-1080'") == 0
    assert one("SELECT last_event_on FROM shipments WHERE order_id='LK-10162'") == "2026-10-16"
