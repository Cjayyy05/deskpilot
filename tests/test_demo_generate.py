"""Tests for the synthetic ticket generator in demo/. Offline, no model calls."""

from __future__ import annotations

import random
import re
from datetime import date, datetime, time, timedelta

import pytest

from agent.core.types import TicketInput
from agent.domains.shop.build_db import build
from agent.domains.shop.clock import SHOP_TODAY
from demo.generate import (
    DEFAULT_SEED,
    alias_email,
    generate,
    main,
    mistype,
    read_records,
    write_records,
)
from demo.shopdata import load_shop
from demo.style import add_typos, apply_quality
from demo.summary import DESIGN_RANGES, check, pick_samples, summarize, text_of
from demo.volume import TODAY_CUTOFF_HOUR, WINDOW_DAYS, allocate, eastern_offset

LK_NUMBER = re.compile(r"(?i)\bLK-?(\d{4,6})\b")
BARE_NUMBER = re.compile(r"(?i)\border (?:no\. |number |#)?(\d{4,6})\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    path = tmp_path_factory.mktemp("shop") / "shop.sqlite"
    build(path)
    return load_shop(path)


@pytest.fixture(scope="module")
def records(shop):
    return generate(shop)


def _visible_text(record: dict) -> str:
    return (record["ticket"].get("subject") or "") + "\n" + text_of(record)


# --- Reproducibility and validity ----------------------------------------------------------


def test_same_seed_gives_byte_identical_output(shop, tmp_path):
    a = write_records(generate(shop, 120, 7), tmp_path / "a.jsonl")
    b = write_records(generate(shop, 120, 7), tmp_path / "b.jsonl")
    assert a == b
    assert (tmp_path / "a.jsonl").read_bytes() == (tmp_path / "b.jsonl").read_bytes()


def test_different_seed_gives_different_output(shop, tmp_path):
    assert write_records(generate(shop, 60, 1), tmp_path / "a.jsonl") != write_records(
        generate(shop, 60, 2), tmp_path / "b.jsonl"
    )


def test_written_file_round_trips(records, tmp_path):
    write_records(records, tmp_path / "t.jsonl")
    assert read_records(tmp_path / "t.jsonl") == records


def test_every_record_is_a_valid_ticket_input(records):
    assert len(records) == 400
    for record in records:
        ticket = TicketInput.model_validate(record["ticket"])
        assert all(m.role == "user" and m.content for m in ticket.messages)
        assert ticket.ticket_id.startswith("DEMO-")


def test_ticket_ids_are_unique_and_follow_arrival_order(records):
    ids = [r["ticket"]["ticket_id"] for r in records]
    assert len(set(ids)) == len(ids)
    arrivals = [datetime.fromisoformat(r["arrived_at"]) for r in records]
    assert arrivals == sorted(arrivals)


def test_channel_specific_shape(records):
    for r in records:
        t = r["ticket"]
        if t["channel"] == "chat":
            assert "subject" not in t
            assert 1 <= len(t["messages"]) <= 4
        else:
            assert len(t["messages"]) == 1
            assert t.get("customer_email"), "email and web form always carry an address"


# --- Times ---------------------------------------------------------------------------------


def test_no_arrival_after_the_shops_today(records, shop):
    cutoff = datetime.combine(shop.today, time(TODAY_CUTOFF_HOUR))
    start = shop.today - timedelta(days=WINDOW_DAYS - 1)
    for r in records:
        arrived = datetime.fromisoformat(r["arrived_at"])
        assert arrived.tzinfo is not None
        assert arrived.date() <= SHOP_TODAY
        assert arrived.replace(tzinfo=None) < cutoff
        assert arrived.date() >= start


def test_eastern_offset_switches_on_the_first_sunday_of_november():
    assert eastern_offset(datetime(2026, 10, 31, 12)) == timedelta(hours=-4)
    assert eastern_offset(datetime(2026, 11, 1, 1, 30)) == timedelta(hours=-4)
    assert eastern_offset(datetime(2026, 11, 1, 3)) == timedelta(hours=-5)
    assert eastern_offset(datetime(2026, 3, 8, 3)) == timedelta(hours=-4)
    assert eastern_offset(datetime(2026, 3, 7, 12)) == timedelta(hours=-5)


def test_allocate_keeps_the_total_and_follows_weights():
    weights = {date(2026, 1, d): w for d, w in zip(range(1, 5), (1.0, 2.0, 3.0, 4.0), strict=True)}
    days = allocate(100, weights)
    assert len(days) == 100
    assert [days.count(d) for d in weights] == [10, 20, 30, 40]


# --- References to the shop data -----------------------------------------------------------


def test_every_referenced_order_and_customer_exists(records, shop):
    for r in records:
        refs = r["meta"]["refs"]
        if refs["sender_kind"] == "customer":
            assert refs["customer_id"] in shop.customers
        if refs["order_id"] is not None:
            order = shop.orders[refs["order_id"]]
            assert refs["order_owner_id"] == order.customer_id
            if r["meta"]["flaw"] != "someone_elses_order" and r["meta"]["topic"] != "manipulation":
                assert order.customer_id == refs["customer_id"], r["ticket"]["ticket_id"]
        if refs["named_customer_id"] is not None:
            assert refs["named_customer_id"] in shop.customers
            assert refs["named_customer_id"] != refs["customer_id"]


def test_order_numbers_in_text_are_the_referenced_ones(records):
    for r in records:
        refs = r["meta"]["refs"]
        allowed = {refs["order_id"], refs["mistyped_order_id"]} - {None}
        text = _visible_text(r)
        found = {f"LK-{n}" for n in LK_NUMBER.findall(text) + BARE_NUMBER.findall(text)}
        assert found <= allowed, (r["ticket"]["ticket_id"], found, allowed)
        if refs["order_number_text"]:
            assert refs["order_number_text"] in text
            assert r["meta"]["gives_order_number"]


def test_every_email_is_a_database_customer_or_a_recorded_alias(records, shop):
    from demo.phrases import NON_CUSTOMER_SENDERS

    known = shop.emails
    for r in records:
        refs = r["meta"]["refs"]
        emails = set(EMAIL.findall(text_of(r)))
        if r["ticket"].get("customer_email"):
            emails.add(r["ticket"]["customer_email"])
        for email in emails:
            assert (
                email.lower() in known
                or email == refs["alias_email"]
                or email in NON_CUSTOMER_SENDERS
            ), (r["ticket"]["ticket_id"], email)
        if refs["alias_email"]:
            assert refs["alias_email"].lower() not in known


def test_tickets_are_true_to_the_order_on_the_day_they_arrive(records, shop):
    for r in records:
        order_id = r["meta"]["refs"]["order_id"]
        if order_id is None:
            continue
        order = shop.orders[order_id]
        day = datetime.fromisoformat(r["arrived_at"]).date()
        assert order.placed_on <= day, r["ticket"]["ticket_id"]
        topic = r["meta"]["topic"]
        if topic in (
            "return_request",
            "return_eligibility",
            "damaged_or_wrong",
            "delivered_not_received",
            "warranty_claim",
        ):
            assert order.delivered_on is not None and order.delivered_on <= day
        if topic == "order_status":
            assert order.delivered_on is None or day < order.delivered_on


def test_deliberate_mistakes_are_really_wrong(records, shop):
    flaws = [r for r in records if r["meta"]["flaw"]]
    assert {r["meta"]["flaw"] for r in flaws} == {
        "mistyped_order_number",
        "unknown_email",
        "someone_elses_order",
    }
    for r in flaws:
        refs = r["meta"]["refs"]
        if r["meta"]["flaw"] == "mistyped_order_number":
            own = {o.order_id for o in shop.orders_of(refs["customer_id"])}
            assert refs["mistyped_order_id"] != refs["order_id"]
            assert refs["mistyped_order_id"] not in own
        elif r["meta"]["flaw"] == "someone_elses_order":
            assert refs["customer_id"] != refs["order_owner_id"]


def test_mistype_and_alias_helpers(shop):
    rng = random.Random(3)
    for _ in range(200):
        wrong = mistype("LK-10123", {"LK-10124"}, rng)
        assert wrong not in ("LK-10123", "LK-10124")
        assert re.fullmatch(r"LK-\d{4,6}", wrong)
    customer = shop.customers["C-1007"]
    for _ in range(50):
        assert alias_email(customer, shop.emails, rng) not in shop.emails


# --- Shape of the inbox --------------------------------------------------------------------


@pytest.mark.parametrize("seed", [DEFAULT_SEED, 1, 2, 3])
def test_distributions_are_within_the_designed_ranges(shop, seed):
    summary = summarize(generate(shop, 400, seed), shop.today)
    failures = [row for row in check(summary) if not row[4]]
    assert not failures, failures
    assert summary["after_today_cutoff"] == 0


def test_design_ranges_cover_the_requested_shape():
    for name in (
        "channel.email",
        "channel.web_form",
        "channel.chat",
        "weekend_share",
        "weekday_vs_weekend_per_day",
        "working_hours_share",
        "route.handoff",
        "group.money_or_order_change",
        "group.complaint",
        "group.privacy",
        "group.manipulation",
        "tied_to_real_order",
        "deliberate_mistake",
        "group.unrelated",
    ):
        assert name in DESIGN_RANGES
    assert DESIGN_RANGES["route.handoff"][1] < 0.5, "a minority need a human"


def test_every_week_of_the_window_has_tickets(records, shop):
    summary = summarize(records, shop.today)
    assert len(summary["week_counts"]) == WINDOW_DAYS // 7
    assert min(summary["week_counts"]) > 0


def test_every_topic_appears(records):
    from demo.topics import TOPICS

    seen = {r["meta"]["topic"] for r in records}
    rare = {"safety", "lost_or_late", "vendor_pitch", "delivered_not_received"}
    assert {t.name for t in TOPICS} - rare <= seen


# --- Text quality --------------------------------------------------------------------------


def test_text_varies_in_length_and_wording(records):
    words = [len(text_of(r).split()) for r in records]
    assert min(words) <= 5 and max(words) >= 40
    first_sentences = {re.split(r"[.?!\n]", text_of(r).lower(), maxsplit=1)[0] for r in records}
    assert len(first_sentences) / len(records) > 0.6
    personas = {r["meta"]["persona"] for r in records}
    qualities = {r["meta"]["quality"] for r in records}
    assert len(personas) == 8 and qualities == {"clean", "light", "sloppy", "texting"}


def test_no_unfilled_template_slots(records):
    for r in records:
        text = _visible_text(r)
        assert "{" not in text and "}" not in text, r["ticket"]["ticket_id"]


def test_typos_never_touch_order_numbers_or_emails():
    rng = random.Random(0)
    text = "Please check order LK-10123 and email sarah.lindqvist@example.com about delivery"
    for _ in range(200):
        for quality in ("light", "sloppy", "texting"):
            out = apply_quality(text, quality, rng)
            assert "LK-10123" in out and "sarah.lindqvist@example.com" in out
    assert add_typos("ok", 3, rng) == "ok"


def test_varied_samples_are_ten_different_topics(records):
    samples = pick_samples(records, 10, DEFAULT_SEED)
    assert len(samples) == 10
    assert len({s["meta"]["topic"] for s in samples}) == 10
    assert {s["ticket"]["channel"] for s in samples} == {"email", "web_form", "chat"}


# --- Command line --------------------------------------------------------------------------


def test_cli_writes_tickets_and_metadata(shop, tmp_path, capsys):
    out = tmp_path / "tickets.jsonl"
    code = main(
        [
            "--count",
            "80",
            "--seed",
            "5",
            "--db",
            str(shop.path),
            "--out",
            str(out),
            "--samples",
            "3",
        ]
    )
    assert code == 0
    assert len(read_records(out)) == 80
    meta = (tmp_path / "tickets.meta.json").read_text(encoding="utf-8")
    assert '"seed": 5' in meta and "database_content_sha256" in meta
    printed = capsys.readouterr().out
    assert "Design ranges" in printed and "sample tickets" in printed


def test_cli_explains_a_missing_database(tmp_path, capsys):
    code = main(["--db", str(tmp_path / "missing.sqlite"), "--out", str(tmp_path / "t.jsonl")])
    assert code == 1
    assert "build_db" in capsys.readouterr().err
