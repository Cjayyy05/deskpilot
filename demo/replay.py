"""Send generated tickets to the agent service, slowly, resumably, and only when told to.

Every ticket sent to the real service runs the real agent, which costs model money. So:

- ``--dry-run`` sends nothing (not even a health check) and prints what would happen.
- Without ``--dry-run`` the script still sends nothing unless ``--confirm-send`` is given.
  It prints the ticket count first either way.
- ``--limit N`` sends at most N tickets this run. Start small.
- Results are appended to a JSON Lines file one ticket at a time. Run the same command again
  after an interruption and it skips tickets that already succeeded; failed ones are retried.

Settings come from the environment or ``.env``: ``DESKPILOT_SERVICE_URL`` (default
``http://localhost:8000``) and ``DESKPILOT_SERVICE_KEY``. ``--url`` overrides the address.

    uv run --no-sync python -m demo.replay --dry-run
    uv run --no-sync python -m demo.replay --limit 5 --confirm-send
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from collections import Counter
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv
from pydantic import ValidationError

from agent.core.types import TicketInput, TicketResult

from .generate import DEFAULT_OUT, OUTPUT_DIR

DEFAULT_URL = "http://localhost:8000"
DEFAULT_RESULTS = OUTPUT_DIR / "replay_results.jsonl"
DEFAULT_RATE = 0.5  # tickets per second: one every two seconds
MAX_CONSECUTIVE_ERRORS = 5
EXIT_OK, EXIT_FAILED, EXIT_REFUSED, EXIT_INTERRUPTED = 0, 1, 2, 130


class RateLimiter:
    """At most ``rate`` calls per second: waits so calls are at least 1/rate seconds apart."""

    def __init__(
        self,
        rate: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate <= 0:
            raise ValueError("rate must be positive")
        self.interval = 1.0 / rate
        self.clock = clock
        self.sleep = sleep
        self._next: float | None = None

    def wait(self) -> None:
        now = self.clock()
        if self._next is not None and now < self._next:
            self.sleep(self._next - now)
            now = self.clock()
        self._next = max(now, self._next or now) + self.interval


def load_tickets(path: Path) -> list[tuple[str, TicketInput]]:
    """(arrived_at, ticket) pairs in file order. Raises ValueError on a bad line."""
    pairs = []
    with Path(path).open(encoding="utf-8") as fh:
        for n, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                pairs.append((record["arrived_at"], TicketInput.model_validate(record["ticket"])))
            except (json.JSONDecodeError, KeyError, ValidationError) as exc:
                raise ValueError(f"{path} line {n} is not a valid ticket record: {exc}") from exc
    return pairs


def load_results(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    rows = []
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # a line cut short by an interruption: that ticket is retried
    return rows


def done_ids(results: list[dict]) -> set[str]:
    return {r["ticket_id"] for r in results if r.get("status") == "ok"}


def _append(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def summarize_results(results: list[dict]) -> str:
    """Decisions, reasons, categories, cost and latency over the latest result per ticket."""
    latest: dict[str, dict] = {}
    for row in results:  # a success wins; otherwise the most recent attempt
        previous = latest.get(row["ticket_id"])
        if previous is None or previous.get("status") != "ok":
            latest[row["ticket_id"]] = row
    ok = [r["result"] for r in latest.values() if r.get("status") == "ok"]
    failed = [r for r in latest.values() if r.get("status") != "ok"]
    lines = [f"Tickets with a result: {len(ok)}; still failing: {len(failed)}"]
    if not ok:
        return "\n".join(lines)
    decisions = Counter(r["decision"] for r in ok)
    lines.append(
        "Decisions: "
        + ", ".join(f"{k} {v} ({v / len(ok):.0%})" for k, v in decisions.most_common())
    )
    reasons = Counter(r["handoff_reason"] for r in ok if r.get("handoff_reason"))
    if reasons:
        lines.append("Handoff reasons: " + ", ".join(f"{k} {v}" for k, v in reasons.most_common()))
    kinds = Counter(r["reply_kind"] for r in ok if r.get("reply_kind"))
    if kinds:
        lines.append("Reply kinds: " + ", ".join(f"{k} {v}" for k, v in kinds.most_common()))
    categories = Counter(r["category"] for r in ok)
    lines.append("Categories: " + ", ".join(f"{k} {v}" for k, v in categories.most_common()))
    costs = [r["cost_usd"] for r in ok if r.get("cost_usd") is not None]
    unknown = len(ok) - len(costs)
    lines.append(
        f"Recorded cost: ${sum(costs):.4f} over {len(costs)} tickets"
        + (f" ({unknown} with unknown cost)" if unknown else "")
    )
    tokens_in = sum(r.get("input_tokens", 0) for r in ok)
    tokens_out = sum(r.get("output_tokens", 0) for r in ok)
    lines.append(f"Tokens: {tokens_in} in, {tokens_out} out")
    latencies = [r.get("latency_ms", 0) for r in ok]
    lines.append(f"Latency: median {statistics.median(latencies):.0f} ms, max {max(latencies)} ms")
    models = Counter(f"{r['model']} / prompt {r['prompt_version']}" for r in ok)
    lines.append("Model: " + ", ".join(f"{k} ({v})" for k, v in models.most_common()))
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m demo.replay",
        description="Send generated tickets to the DeskPilot agent service.",
    )
    parser.add_argument(
        "--in",
        dest="tickets",
        type=Path,
        default=DEFAULT_OUT,
        help="tickets file from demo.generate",
    )
    parser.add_argument(
        "--results",
        type=Path,
        default=DEFAULT_RESULTS,
        help="JSON Lines file results are appended to (also used to resume)",
    )
    parser.add_argument("--url", help="service address (default: DESKPILOT_SERVICE_URL)")
    parser.add_argument(
        "--rate",
        type=float,
        default=DEFAULT_RATE,
        help="most tickets per second (default %(default)s)",
    )
    parser.add_argument("--limit", type=int, help="send at most this many tickets this run")
    parser.add_argument("--timeout", type=float, default=120.0, help="seconds per request")
    parser.add_argument(
        "--cost-per-ticket",
        type=float,
        help="your estimate in US dollars, to print an estimated total",
    )
    parser.add_argument("--dry-run", action="store_true", help="send nothing, show the plan")
    parser.add_argument(
        "--confirm-send",
        action="store_true",
        help="really send the tickets (runs the real agent, costs money)",
    )
    return parser


def main(
    argv: list[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    out=None,
) -> int:
    out = out or sys.stdout
    say = lambda *a: print(*a, file=out, flush=True)  # noqa: E731
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.rate <= 0:
        parser.error("--rate must be positive")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    if env is None:
        load_dotenv()  # does not override variables already set
        env = os.environ
    url = (args.url or env.get("DESKPILOT_SERVICE_URL") or DEFAULT_URL).rstrip("/")
    key = (env.get("DESKPILOT_SERVICE_KEY") or "").strip()

    try:
        tickets = load_tickets(args.tickets)
    except FileNotFoundError:
        say(
            f"No tickets file at {args.tickets}. Generate it: uv run --no-sync python -m "
            "demo.generate"
        )
        return EXIT_FAILED
    except ValueError as exc:
        say(str(exc))
        return EXIT_FAILED
    results = load_results(args.results)
    done = done_ids(results)
    pending = [(a, t) for a, t in tickets if t.ticket_id not in done]
    to_send = pending[: args.limit] if args.limit else pending

    say(f"Tickets in {args.tickets}: {len(tickets)}")
    say(f"Already sent successfully (from {args.results}): {len(tickets) - len(pending)}")
    say(f"Tickets to send this run: {len(to_send)}")
    say(f"Service: {url}/tickets   key: {'set' if key else 'NOT SET'}")
    seconds = (len(to_send) - 1) / args.rate if to_send else 0
    say(f"Rate: at most {args.rate:g} per second, so at least {seconds / 60:.1f} minutes")
    if args.cost_per_ticket is not None:
        say(
            f"Estimated model cost: {len(to_send)} x ${args.cost_per_ticket:g} = "
            f"${len(to_send) * args.cost_per_ticket:.2f}"
        )
    else:
        say(
            "Estimated model cost: unknown. Pass --cost-per-ticket with your model's "
            "measured cost per ticket to see a total."
        )

    if args.dry_run:
        for arrived, ticket in to_send[:5]:
            preview = ticket.messages[-1].content or ""
            preview = " ".join(preview.split())[:70]
            say(
                f"  would send {ticket.ticket_id} ({ticket.channel.value}, arrived {arrived}): "
                f"{preview}"
            )
        if len(to_send) > 5:
            say(f"  ... and {len(to_send) - 5} more")
        say("Dry run: nothing was sent.")
        return EXIT_OK
    if not to_send:
        say("Nothing to send.")
        say(summarize_results(results))
        return EXIT_OK
    if not args.confirm_send:
        say(
            f"Refusing to send {len(to_send)} tickets without --confirm-send. Each one runs the "
            "real agent and costs model money. Preview with --dry-run, start with --limit 5."
        )
        return EXIT_REFUSED
    if not key:
        say("DESKPILOT_SERVICE_KEY is not set (environment or .env). Nothing was sent.")
        return EXIT_REFUSED

    headers = {"X-DeskPilot-Key": key}
    limiter = RateLimiter(args.rate, clock, sleep)
    sent = errors = consecutive = 0
    code = EXIT_OK
    with httpx.Client(timeout=args.timeout) as client:
        try:
            health = client.get(f"{url}/health", timeout=10)
            health.raise_for_status()
        except httpx.HTTPError as exc:
            say(f"Service health check failed at {url}/health: {exc}. Nothing was sent.")
            return EXIT_FAILED
        try:
            for arrived, ticket in to_send:
                limiter.wait()
                row = {
                    "ticket_id": ticket.ticket_id,
                    "arrived_at": arrived,
                    "sent_at": datetime.now(UTC).isoformat(timespec="seconds"),
                }
                try:
                    response = client.post(
                        f"{url}/tickets", json=ticket.model_dump(mode="json"), headers=headers
                    )
                except httpx.TransportError as exc:
                    say(
                        f"Could not reach the service ({type(exc).__name__}: {exc}). Stopping; "
                        "run the same command again to resume."
                    )
                    code = EXIT_FAILED
                    break
                if response.status_code in (401, 403):
                    say(f"The service rejected the key (HTTP {response.status_code}). Stopping.")
                    code = EXIT_FAILED
                    break
                if response.status_code == 503:
                    say(
                        f"The service is unavailable (HTTP 503): {response.text[:200]}. "
                        "Stopping; run the same command again to resume."
                    )
                    code = EXIT_FAILED
                    break
                if response.status_code == 200:
                    try:
                        result = TicketResult.model_validate(response.json())
                    except (ValueError, ValidationError) as exc:
                        row |= {
                            "status": "error",
                            "http_status": 200,
                            "error": f"invalid TicketResult: {exc}"[:500],
                        }
                    else:
                        row |= {"status": "ok", "result": result.model_dump(mode="json")}
                else:
                    row |= {
                        "status": "error",
                        "http_status": response.status_code,
                        "error": response.text[:500],
                    }
                _append(args.results, row)
                if row["status"] == "ok":
                    sent += 1
                    consecutive = 0
                    r = row["result"]
                    detail = r["handoff_reason"] or r["reply_kind"]
                    say(f"  {ticket.ticket_id}: {r['decision']} ({detail}), {r['category']}")
                else:
                    errors += 1
                    consecutive += 1
                    say(f"  {ticket.ticket_id}: error HTTP {row['http_status']}")
                    if consecutive >= MAX_CONSECUTIVE_ERRORS:
                        say(f"{consecutive} errors in a row. Stopping; check the service logs.")
                        code = EXIT_FAILED
                        break
        except KeyboardInterrupt:
            say("Interrupted. Run the same command again to resume.")
            code = EXIT_INTERRUPTED

    say("")
    say(f"This run: {sent} sent, {errors} failed.")
    say(summarize_results(load_results(args.results)))
    if code == EXIT_OK and errors:
        code = EXIT_FAILED
    return code


if __name__ == "__main__":
    raise SystemExit(main())
