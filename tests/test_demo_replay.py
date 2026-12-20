"""Tests for demo/replay.py against the local fake service. Offline, no model calls."""

from __future__ import annotations

import io
import json
import time

import pytest

from agent.domains.shop.build_db import build
from demo.fake_service import FAKE_MODEL, FakeService, fake_decide
from demo.generate import generate, write_records
from demo.replay import (
    EXIT_FAILED,
    EXIT_INTERRUPTED,
    EXIT_OK,
    EXIT_REFUSED,
    RateLimiter,
    load_results,
    load_tickets,
    main,
    summarize_results,
)
from demo.shopdata import load_shop

KEY = "test-key"
COUNT = 8


@pytest.fixture(scope="module")
def tickets_file(tmp_path_factory):
    folder = tmp_path_factory.mktemp("replay")
    db = folder / "shop.sqlite"
    build(db)
    path = folder / "tickets.jsonl"
    write_records(generate(load_shop(db), COUNT, 11), path)
    return path


@pytest.fixture
def service():
    with FakeService(KEY) as fake:
        yield fake


class FakeClock:
    """Time that moves only when the replay sleeps, so rate tests are exact and instant."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def run(args, tickets_file, results, url, *, key=KEY, clock=None, sleep=None):
    out = io.StringIO()
    fake = FakeClock()
    code = main(
        ["--in", str(tickets_file), "--results", str(results), "--url", url, *args],
        env={"DESKPILOT_SERVICE_KEY": key} if key else {},
        clock=clock or fake.clock,
        sleep=sleep or fake.sleep,
        out=out,
    )
    return code, out.getvalue()


# --- Nothing is sent unless asked ----------------------------------------------------------


def test_dry_run_sends_nothing(tickets_file, tmp_path, service):
    results = tmp_path / "results.jsonl"
    code, out = run(["--dry-run", "--confirm-send"], tickets_file, results, service.url)
    assert code == EXIT_OK
    assert service.requests == []  # not even a health check
    assert not results.exists()
    assert f"Tickets to send this run: {COUNT}" in out
    assert "Dry run: nothing was sent." in out
    assert "would send DEMO-00001" in out


def test_dry_run_needs_no_key(tickets_file, tmp_path, service):
    code, out = run(["--dry-run"], tickets_file, tmp_path / "r.jsonl", service.url, key=None)
    assert code == EXIT_OK
    assert "key: NOT SET" in out
    assert service.requests == []


def test_refuses_to_send_without_the_confirmation_flag(tickets_file, tmp_path, service):
    results = tmp_path / "results.jsonl"
    code, out = run([], tickets_file, results, service.url)
    assert code == EXIT_REFUSED
    assert service.requests == []
    assert not results.exists()
    assert f"Refusing to send {COUNT} tickets without --confirm-send" in out
    assert f"Tickets to send this run: {COUNT}" in out  # the count is printed first


def test_refuses_without_a_key(tickets_file, tmp_path, service):
    code, out = run(["--confirm-send"], tickets_file, tmp_path / "r.jsonl", service.url, key=None)
    assert code == EXIT_REFUSED
    assert service.requests == []
    assert "DESKPILOT_SERVICE_KEY is not set" in out


def test_cost_estimate_is_printed(tickets_file, tmp_path, service):
    code, out = run(
        ["--dry-run", "--cost-per-ticket", "0.01", "--limit", "5"],
        tickets_file,
        tmp_path / "r.jsonl",
        service.url,
    )
    assert code == EXIT_OK
    assert "5 x $0.01 = $0.05" in out


# --- Sending -------------------------------------------------------------------------------


def test_sends_every_ticket_and_summarizes(tickets_file, tmp_path, service):
    results = tmp_path / "results.jsonl"
    code, out = run(["--confirm-send"], tickets_file, results, service.url)
    assert code == EXIT_OK
    expected = [t.ticket_id for _, t in load_tickets(tickets_file)]
    assert service.received == expected
    rows = load_results(results)
    assert [r["ticket_id"] for r in rows] == expected
    assert all(r["status"] == "ok" and r["result"]["model"] == FAKE_MODEL for r in rows)
    assert all(r["arrived_at"] for r in rows), "arrival time is kept for loading into the Sheet"
    assert f"This run: {COUNT} sent, 0 failed." in out
    assert "Decisions:" in out and "Categories:" in out and "Recorded cost: $0.0000" in out


def test_limit_sends_only_that_many(tickets_file, tmp_path, service):
    code, out = run(
        ["--confirm-send", "--limit", "3"], tickets_file, tmp_path / "r.jsonl", service.url
    )
    assert code == EXIT_OK
    assert len(service.received) == 3


def test_wrong_key_stops_at_once(tickets_file, tmp_path, service):
    code, out = run(
        ["--confirm-send"], tickets_file, tmp_path / "r.jsonl", service.url, key="wrong"
    )
    assert code == EXIT_FAILED
    assert service.received == []
    assert sum(1 for m, p in service.requests if p == "/tickets") == 1
    assert "rejected the key" in out


def test_unreachable_service_sends_nothing(tickets_file, tmp_path):
    with FakeService(KEY) as fake:
        url = fake.url
    code, out = run(["--confirm-send"], tickets_file, tmp_path / "r.jsonl", url)
    assert code == EXIT_FAILED
    assert "health check failed" in out


# --- Rate limit ----------------------------------------------------------------------------


def test_rate_limiter_spaces_calls():
    fake = FakeClock()
    limiter = RateLimiter(2.0, fake.clock, fake.sleep)
    for _ in range(5):
        limiter.wait()
    assert fake.sleeps == pytest.approx([0.5, 0.5, 0.5, 0.5])


def test_rate_limiter_does_not_sleep_when_calls_are_already_slow():
    fake = FakeClock()
    limiter = RateLimiter(2.0, fake.clock, fake.sleep)
    for _ in range(3):
        limiter.wait()
        fake.now += 1.0  # the request itself took a second
    assert fake.sleeps == []


def test_replay_obeys_the_rate(tickets_file, tmp_path, service):
    fake = FakeClock()
    code, _ = run(
        ["--confirm-send", "--rate", "2"],
        tickets_file,
        tmp_path / "r.jsonl",
        service.url,
        clock=fake.clock,
        sleep=fake.sleep,
    )
    assert code == EXIT_OK
    assert len(service.received) == COUNT
    assert sum(fake.sleeps) == pytest.approx((COUNT - 1) * 0.5)


def test_replay_obeys_the_rate_in_real_time(tickets_file, tmp_path, service):
    start = time.monotonic()
    code, _ = run(
        ["--confirm-send", "--rate", "20", "--limit", "5"],
        tickets_file,
        tmp_path / "r.jsonl",
        service.url,
        clock=time.monotonic,
        sleep=time.sleep,
    )
    assert code == EXIT_OK
    assert time.monotonic() - start >= 4 * 0.05 * 0.95


# --- Resume --------------------------------------------------------------------------------


def test_resume_after_limit_sends_the_rest_once(tickets_file, tmp_path, service):
    results = tmp_path / "results.jsonl"
    run(["--confirm-send", "--limit", "3"], tickets_file, results, service.url)
    code, out = run(["--confirm-send"], tickets_file, results, service.url)
    assert code == EXIT_OK
    assert "Already sent successfully" in out and f"Tickets to send this run: {COUNT - 3}" in out
    assert len(service.received) == COUNT
    assert len(set(service.received)) == COUNT
    code, out = run(["--confirm-send"], tickets_file, results, service.url)
    assert code == EXIT_OK and "Nothing to send." in out
    assert len(service.received) == COUNT


def test_resume_after_an_outage(tickets_file, tmp_path):
    results = tmp_path / "results.jsonl"
    with FakeService(KEY, unavailable_after=3) as flaky:
        code, out = run(["--confirm-send"], tickets_file, results, flaky.url)
        first = list(flaky.received)
    assert code == EXIT_FAILED and "unavailable" in out
    assert len(first) == 3
    with FakeService(KEY) as healthy:
        code, _ = run(["--confirm-send"], tickets_file, results, healthy.url)
        second = list(healthy.received)
    assert code == EXIT_OK
    assert len(second) == COUNT - 3
    assert set(first).isdisjoint(second)
    assert len({r["ticket_id"] for r in load_results(results) if r["status"] == "ok"}) == COUNT


def test_resume_after_ctrl_c(tickets_file, tmp_path, service):
    results = tmp_path / "results.jsonl"
    fake = FakeClock()
    calls = {"n": 0}

    def interrupting_sleep(seconds: float) -> None:
        calls["n"] += 1
        if calls["n"] == 3:
            raise KeyboardInterrupt
        fake.sleep(seconds)

    code, out = run(
        ["--confirm-send"],
        tickets_file,
        results,
        service.url,
        clock=fake.clock,
        sleep=interrupting_sleep,
    )
    assert code == EXIT_INTERRUPTED and "Interrupted" in out
    sent_before = list(service.received)
    assert len(sent_before) == 3
    code, _ = run(["--confirm-send"], tickets_file, results, service.url)
    assert code == EXIT_OK
    assert sorted(service.received) == sorted(set(service.received))
    assert len(service.received) == COUNT


def test_failed_tickets_are_recorded_and_retried(tickets_file, tmp_path):
    results = tmp_path / "results.jsonl"
    ids = [t.ticket_id for _, t in load_tickets(tickets_file)]
    with FakeService(KEY, fail_ids={ids[1]}) as failing:
        code, out = run(["--confirm-send"], tickets_file, results, failing.url)
    assert code == EXIT_FAILED
    assert "error HTTP 500" in out and "still failing: 1" in out
    with FakeService(KEY) as healthy:
        code, out = run(["--confirm-send"], tickets_file, results, healthy.url)
        assert healthy.received == [ids[1]]
    assert code == EXIT_OK and "still failing: 0" in out


def test_stops_after_repeated_errors(tickets_file, tmp_path):
    ids = {t.ticket_id for _, t in load_tickets(tickets_file)}
    with FakeService(KEY, fail_ids=ids) as broken:
        code, out = run(["--confirm-send"], tickets_file, tmp_path / "r.jsonl", broken.url)
    assert code == EXIT_FAILED
    assert "5 errors in a row" in out
    assert len(load_results(tmp_path / "r.jsonl")) == 5


def test_a_line_cut_short_by_an_interruption_is_retried(tmp_path):
    results = tmp_path / "r.jsonl"
    good = {"ticket_id": "DEMO-00001", "status": "ok", "result": {}}
    results.write_text(json.dumps(good) + "\n" + '{"ticket_id": "DEMO-00002", "sta', "utf-8")
    assert [r["ticket_id"] for r in load_results(results)] == ["DEMO-00001"]


def test_bad_tickets_file_is_reported(tmp_path, service):
    bad = tmp_path / "bad.jsonl"
    bad.write_text(
        '{"arrived_at": "x", "ticket": {"ticket_id": "A", "channel": "fax"}}\n', encoding="utf-8"
    )
    code, out = run(["--dry-run"], bad, tmp_path / "r.jsonl", service.url)
    assert code == EXIT_FAILED and "line 1 is not a valid ticket record" in out


# --- The fake itself -----------------------------------------------------------------------


def test_fake_service_speaks_the_contract(tickets_file, service):
    import httpx

    _, ticket = load_tickets(tickets_file)[0]
    body = ticket.model_dump(mode="json")
    assert httpx.get(f"{service.url}/health").json() == {"status": "ok"}
    assert httpx.post(f"{service.url}/tickets", json=body).status_code == 401
    assert (
        httpx.post(
            f"{service.url}/tickets", json={"x": 1}, headers={"X-DeskPilot-Key": KEY}
        ).status_code
        == 422
    )
    ok = httpx.post(f"{service.url}/tickets", json=body, headers={"X-DeskPilot-Key": KEY})
    assert ok.status_code == 200 and ok.json()["ticket_id"] == ticket.ticket_id


def test_fake_decisions_are_valid_results(tickets_file):
    for _, ticket in load_tickets(tickets_file):
        assert fake_decide(ticket).model == FAKE_MODEL


def test_summary_counts_the_latest_result_per_ticket():
    rows = [
        {"ticket_id": "A", "status": "error", "http_status": 500},
        {"ticket_id": "A", "status": "ok", "result": _result("A", "handoff", "refund_or_money")},
        {"ticket_id": "B", "status": "ok", "result": _result("B", "auto_reply", None)},
        {"ticket_id": "C", "status": "error", "http_status": 500},
    ]
    text = summarize_results(rows)
    assert "Tickets with a result: 2; still failing: 1" in text
    assert "Handoff reasons: refund_or_money 1" in text


def _result(ticket_id, decision, reason):
    return {
        "ticket_id": ticket_id,
        "decision": decision,
        "handoff_reason": reason,
        "reply_kind": None if reason else "answer",
        "category": "refunds",
        "reply": "x",
        "model": "m",
        "prompt_version": "p",
        "cost_usd": 0.001,
        "latency_ms": 10,
        "input_tokens": 5,
        "output_tokens": 3,
        "trace_id": "t",
    }
