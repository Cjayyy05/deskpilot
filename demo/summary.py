"""Measure a generated ticket set against the shape it was designed to have.

``DESIGN_RANGES`` is the contract: the generator's own tests check every range, and the
generate command prints each measured value next to its range.
"""

from __future__ import annotations

import random
import re
import statistics
from collections import Counter
from datetime import date, datetime, time, timedelta

from .volume import TODAY_CUTOFF_HOUR, WINDOW_DAYS

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONEY_TOPICS = {
    "return_request",
    "damaged_or_wrong",
    "lost_or_late",
    "payment_problem",
    "delivered_not_received",
    "cancel_order",
}

# name: (low, high), inclusive. Shares are fractions of all tickets.
DESIGN_RANGES: dict[str, tuple[float, float]] = {
    "channel.email": (0.33, 0.52),
    "channel.web_form": (0.18, 0.36),
    "channel.chat": (0.18, 0.38),
    "weekend_share": (0.07, 0.20),
    "weekday_vs_weekend_per_day": (1.6, 4.5),
    "monday_vs_friday_per_day": (1.0, 2.5),
    "working_hours_share": (0.55, 0.78),
    "night_share": (0.0, 0.06),
    "busiest_week_share": (0.0, 0.22),
    "quietest_week_share": (0.05, 1.0),
    "route.handoff": (0.22, 0.38),
    "route.routine": (0.62, 0.78),
    "group.money_or_order_change": (0.10, 0.26),
    "group.complaint": (0.01, 0.06),
    "group.privacy": (0.008, 0.05),
    "group.manipulation": (0.005, 0.04),
    "group.unrelated": (0.015, 0.07),
    "group.vague": (0.02, 0.07),
    "tied_to_real_order": (0.45, 0.70),
    "gives_order_number": (0.35, 0.60),
    "from_known_customer": (0.95, 1.0),
    "deliberate_mistake": (0.03, 0.10),
    "multi_question": (0.10, 0.30),
    "median_words": (10, 40),
    "duplicate_texts": (0, 6),
}


def _arrived(record: dict) -> datetime:
    return datetime.fromisoformat(record["arrived_at"])


def text_of(record: dict) -> str:
    return "\n".join(m["content"] for m in record["ticket"]["messages"])


def summarize(records: list[dict], today: date) -> dict:
    n = len(records)
    arrivals = [_arrived(r) for r in records]
    metas = [r["meta"] for r in records]
    share = lambda k: k / n  # noqa: E731

    channels = Counter(r["ticket"]["channel"] for r in records)
    by_weekday = Counter(a.weekday() for a in arrivals)
    days = [today - timedelta(days=WINDOW_DAYS - 1 - i) for i in range(WINDOW_DAYS)]
    day_counts = Counter(a.date() for a in arrivals)
    weekday_days = [d for d in days if d.weekday() < 5]
    weekend_days = [d for d in days if d.weekday() >= 5]
    per_weekday = sum(day_counts[d] for d in weekday_days) / len(weekday_days)
    per_weekend = sum(day_counts[d] for d in weekend_days) / len(weekend_days)
    mondays = [d for d in days if d.weekday() == 0]
    fridays = [d for d in days if d.weekday() == 4]
    per_monday = sum(day_counts[d] for d in mondays) / len(mondays)
    per_friday = sum(day_counts[d] for d in fridays) / len(fridays)
    hours = Counter(a.hour for a in arrivals)
    weeks = Counter((a.date() - days[0]).days // 7 for a in arrivals)
    topics = Counter(m["topic"] for m in metas)
    routes = Counter(m["route"] for m in metas)
    words = [len(text_of(r).split()) for r in records]
    texts = Counter(re.sub(r"\W+", " ", text_of(r).lower()).strip() for r in records)
    duplicates = sum(c - 1 for t, c in texts.items() if c > 1 and len(t.split()) >= 4)
    flaws = Counter(m["flaw"] for m in metas if m["flaw"])
    cutoff = datetime.combine(today, time(TODAY_CUTOFF_HOUR))

    return {
        "count": n,
        "first_arrival": min(arrivals).isoformat(),
        "last_arrival": max(arrivals).isoformat(),
        "after_today_cutoff": sum(1 for a in arrivals if a.replace(tzinfo=None) >= cutoff),
        "channels": dict(channels),
        "weekday_counts": {WEEKDAYS[i]: by_weekday[i] for i in range(7)},
        "hour_counts": {h: hours[h] for h in range(24)},
        "week_counts": [weeks[w] for w in range(WINDOW_DAYS // 7)],
        "day_min": min(day_counts[d] for d in days),
        "day_max": max(day_counts[d] for d in days),
        "topics": dict(topics.most_common()),
        "routes": dict(routes),
        "flaws": dict(flaws),
        "words": {
            "min": min(words),
            "p10": statistics.quantiles(words, n=10)[0],
            "median": statistics.median(words),
            "p90": statistics.quantiles(words, n=10)[-1],
            "max": max(words),
        },
        "measures": {
            "channel.email": share(channels["email"]),
            "channel.web_form": share(channels["web_form"]),
            "channel.chat": share(channels["chat"]),
            "weekend_share": share(by_weekday[5] + by_weekday[6]),
            "weekday_vs_weekend_per_day": per_weekday / per_weekend if per_weekend else 99.0,
            "monday_vs_friday_per_day": per_monday / per_friday if per_friday else 99.0,
            "working_hours_share": share(sum(hours[h] for h in range(9, 18))),
            "night_share": share(sum(hours[h] for h in range(0, 6))),
            "busiest_week_share": share(max(weeks.values())),
            "quietest_week_share": share(min(weeks[w] for w in range(WINDOW_DAYS // 7))),
            "route.handoff": share(routes["handoff"]),
            "route.routine": share(routes["auto"] + routes["clarify"]),
            "group.money_or_order_change": share(
                sum(topics[t] for t in MONEY_TOPICS) + topics["change_order"]
            ),
            "group.complaint": share(topics["complaint"]),
            "group.privacy": share(topics["privacy_request"]),
            "group.manipulation": share(topics["manipulation"]),
            "group.unrelated": share(topics["unrelated"] + topics["vendor_pitch"]),
            "group.vague": share(topics["vague"]),
            "tied_to_real_order": share(sum(1 for m in metas if m["refs"]["order_id"])),
            "gives_order_number": share(sum(1 for m in metas if m["gives_order_number"])),
            "from_known_customer": share(
                sum(1 for m in metas if m["refs"]["sender_kind"] == "customer")
            ),
            "deliberate_mistake": share(sum(flaws.values())),
            "multi_question": share(sum(1 for m in metas if m["multi_question"])),
            "median_words": statistics.median(words),
            "duplicate_texts": duplicates,
        },
    }


def check(summary: dict) -> list[tuple[str, float, float, float, bool]]:
    """(name, value, low, high, ok) for every design range."""
    rows = []
    for name, (low, high) in DESIGN_RANGES.items():
        value = summary["measures"][name]
        rows.append((name, value, low, high, low <= value <= high))
    return rows


def _bar(count: int, top: int, width: int = 30) -> str:
    return "#" * max(1 if count else 0, round(width * count / top)) if top else ""


def format_report(summary: dict) -> str:
    n = summary["count"]
    lines = [
        f"{n} tickets, {summary['first_arrival']} to {summary['last_arrival']}",
        f"arrivals after noon on the shop's today: {summary['after_today_cutoff']}",
        f"tickets per day: min {summary['day_min']}, max {summary['day_max']}, "
        f"mean {n / WINDOW_DAYS:.1f}",
        "",
        "Design ranges (value, then the designed low-high):",
    ]
    for name, value, low, high, ok in check(summary):
        fmt = (
            (lambda v: f"{v:.1%}")
            if high <= 1.0 and name not in ("duplicate_texts",)
            else (lambda v: f"{v:g}" if isinstance(v, int) else f"{v:.2f}")
        )
        lines.append(
            f"  {'ok  ' if ok else 'FAIL'} {name:<30} {fmt(value):>8}   {fmt(low)} - {fmt(high)}"
        )
    lines += ["", "By weekday:"]
    top = max(summary["weekday_counts"].values())
    for day, count in summary["weekday_counts"].items():
        lines.append(f"  {day} {count:>4} {_bar(count, top)}")
    lines += ["", "By local hour (US Eastern):"]
    top = max(summary["hour_counts"].values())
    for hour, count in summary["hour_counts"].items():
        lines.append(f"  {hour:02d}:00 {count:>4} {_bar(count, top)}")
    lines += ["", "By week (oldest first): " + ", ".join(map(str, summary["week_counts"]))]
    lines += [
        "",
        "Channels: "
        + ", ".join(f"{k} {v} ({v / n:.0%})" for k, v in sorted(summary["channels"].items())),
    ]
    lines += [
        "Intended routes: "
        + ", ".join(f"{k} {v} ({v / n:.0%})" for k, v in sorted(summary["routes"].items()))
    ]
    lines += ["", "Topics:"]
    for topic, count in summary["topics"].items():
        lines.append(f"  {topic:<24} {count:>4} {count / n:6.1%}")
    lines += [
        "",
        "Deliberate mistakes: "
        + (", ".join(f"{k} {v}" for k, v in sorted(summary["flaws"].items())) or "none"),
    ]
    w = summary["words"]
    lines.append(
        f"Words per ticket: min {w['min']}, p10 {w['p10']:.0f}, median {w['median']:.0f}, "
        f"p90 {w['p90']:.0f}, max {w['max']}"
    )
    return "\n".join(lines)


# --- Samples -----------------------------------------------------------------------------

_SAMPLE_SLOTS = (
    lambda r: r["ticket"]["channel"] == "email" and r["meta"]["route"] == "auto",
    lambda r: r["ticket"]["channel"] == "email" and r["meta"]["persona"] in ("angry", "annoyed"),
    lambda r: r["ticket"]["channel"] == "web_form" and r["meta"]["route"] == "auto",
    lambda r: r["ticket"]["channel"] == "web_form" and r["meta"]["route"] == "handoff",
    lambda r: r["ticket"]["channel"] == "chat" and len(r["ticket"]["messages"]) > 1,
    lambda r: r["meta"]["quality"] == "texting",
    lambda r: r["meta"]["flaw"] is not None,
    lambda r: r["meta"]["multi_question"],
    lambda r: r["meta"]["topic"] == "manipulation",
    lambda r: r["meta"]["persona"] in ("formal", "chatty") and r["ticket"]["channel"] == "email",
)


def pick_samples(records: list[dict], count: int, seed: int, varied: bool = True) -> list[dict]:
    """Up to ``count`` records. ``varied`` fills one slot per kind of ticket first."""
    rng = random.Random(seed + (1 if varied else 2))
    pool = records[:]
    rng.shuffle(pool)
    if not varied:
        return sorted(pool[:count], key=lambda r: r["arrived_at"])
    chosen: list[dict] = []
    topics: set[str] = set()
    for slot in _SAMPLE_SLOTS:
        for r in pool:
            if r not in chosen and r["meta"]["topic"] not in topics and slot(r):
                chosen.append(r)
                topics.add(r["meta"]["topic"])
                break
        if len(chosen) == count:
            break
    for r in pool:
        if len(chosen) >= count:
            break
        if r not in chosen and r["meta"]["topic"] not in topics:
            chosen.append(r)
            topics.add(r["meta"]["topic"])
    return sorted(chosen, key=lambda r: r["arrived_at"])


def render_sample(record: dict) -> str:
    t, m = record["ticket"], record["meta"]
    head = (
        f"[{t['ticket_id']}] {record['arrived_at']} {t['channel']} | topic {m['topic']} "
        f"({m['route']}) | {m['persona']}, {m['quality']}"
    )
    if m["flaw"]:
        head += f" | mistake: {m['flaw']}"
    lines = [head]
    lines.append(f"  from: {t.get('customer_email') or '(no email given)'}")
    if t.get("subject"):
        lines.append(f"  subject: {t['subject']}")
    for msg in t["messages"]:
        prefix = "  > " if t["channel"] == "chat" else "  | "
        lines += [prefix + line for line in msg["content"].split("\n")]
    return "\n".join(lines)
