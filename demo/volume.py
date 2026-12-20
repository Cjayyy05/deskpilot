"""When tickets arrive: the shape of a small shop's support inbox over the weeks before "today".

Times are local to the shop (US Eastern, policy section 1), written as ISO 8601 with the UTC
offset, so a Sheet or dashboard in another timezone still places them correctly.

The model, and why:

- Eight weeks of history, enough for a "tickets per day" chart to show weekly rhythm.
- A gentle upward trend (0.8 to 1.2 across the window): the shop is heading into the holiday
  season, and a flat line looks generated.
- Weekdays busier than weekends, Monday busiest (the weekend backlog arrives).
- Day-to-day noise, so no two Mondays are the same height.
- A spike on 3 and 4 November, when the carrier reported weather delays (the delayed order in
  the shop data, LK-10184, has that event). Real inboxes have days like this.
- "Today" is only half over: tickets stop at noon on the shop's today, so nothing is in the
  future relative to the shop's clock.
- Hours follow working life: most tickets between 9:00 and 18:00, a smaller evening bump when
  people deal with personal email, very few at night. Weekends start later and are flatter.
"""

from __future__ import annotations

import math
import random
from datetime import date, datetime, time, timedelta, timezone

from agent.domains.shop.clock import SHOP_HOLIDAYS

WINDOW_DAYS = 56  # eight weeks, ending on the shop's today
TODAY_CUTOFF_HOUR = 12  # tickets on "today" arrive before noon
TREND_START, TREND_END = 0.8, 1.2
DAY_NOISE_SIGMA = 0.2  # log-normal day-to-day noise
HOLIDAY_FACTOR = 0.35
SPIKE_DAYS = {date(2026, 11, 3): 1.6, date(2026, 11, 4): 1.4}

# Monday first.
WEEKDAY_WEIGHTS = (1.30, 1.15, 1.05, 1.00, 0.90, 0.50, 0.40)

# Relative ticket volume for each local hour, 0 to 23.
WEEKDAY_HOURS = (
    0.30, 0.20, 0.12, 0.10, 0.10, 0.20, 0.50, 1.00, 2.00, 3.00, 3.40, 3.20,
    2.60, 2.80, 3.00, 2.80, 2.50, 2.00, 1.50, 1.80, 2.00, 1.70, 1.10, 0.60,
)  # fmt: skip
WEEKEND_HOURS = (
    0.40, 0.30, 0.15, 0.10, 0.10, 0.10, 0.20, 0.50, 1.00, 1.80, 2.40, 2.60,
    2.50, 2.40, 2.20, 2.00, 1.90, 1.80, 1.70, 1.80, 1.90, 1.60, 1.10, 0.70,
)  # fmt: skip


def eastern_offset(local: datetime) -> timedelta:
    """UTC offset of US Eastern time for a naive local time.

    Daylight time runs from 2:00 on the second Sunday of March to 2:00 on the first Sunday of
    November. Written out by hand so the output is the same on every machine, with or without
    a timezone database.
    """
    year = local.year
    march = date(year, 3, 1)
    dst_start = march + timedelta(days=(6 - march.weekday()) % 7 + 7)
    november = date(year, 11, 1)
    dst_end = november + timedelta(days=(6 - november.weekday()) % 7)
    start = datetime.combine(dst_start, time(2))
    end = datetime.combine(dst_end, time(2))
    return timedelta(hours=-4) if start <= local < end else timedelta(hours=-5)


def to_eastern(local: datetime) -> datetime:
    return local.replace(tzinfo=timezone(eastern_offset(local)))


def window_days(today: date) -> list[date]:
    return [today - timedelta(days=WINDOW_DAYS - 1 - i) for i in range(WINDOW_DAYS)]


def day_weights(today: date, rng: random.Random) -> dict[date, float]:
    days = window_days(today)
    weights: dict[date, float] = {}
    for i, day in enumerate(days):
        trend = TREND_START + (TREND_END - TREND_START) * i / (len(days) - 1)
        w = trend * WEEKDAY_WEIGHTS[day.weekday()]
        w *= math.exp(rng.gauss(0.0, DAY_NOISE_SIGMA))
        if day in SHOP_HOLIDAYS:
            w *= HOLIDAY_FACTOR
        w *= SPIKE_DAYS.get(day, 1.0)
        if day == today:
            w *= sum(WEEKDAY_HOURS[:TODAY_CUTOFF_HOUR]) / sum(WEEKDAY_HOURS)
        weights[day] = w
    return weights


def allocate(count: int, weights: dict[date, float]) -> list[date]:
    """Split ``count`` tickets across days in proportion to their weights.

    Largest-remainder rounding, so the day-to-day noise comes only from ``day_weights`` and
    the weekly rhythm is not drowned by sampling luck over just eight weeks.
    """
    total = sum(weights.values())
    exact = {d: count * w / total for d, w in weights.items()}
    counts = {d: int(x) for d, x in exact.items()}
    by_remainder = sorted(exact, key=lambda d: (exact[d] - counts[d], d), reverse=True)
    for d in by_remainder[: count - sum(counts.values())]:
        counts[d] += 1
    return [d for d in sorted(counts) for _ in range(counts[d])]


def sample_arrivals(count: int, today: date, rng: random.Random) -> list[datetime]:
    """``count`` arrival times, oldest first, timezone-aware in US Eastern time."""
    chosen = allocate(count, day_weights(today, rng))
    arrivals: list[datetime] = []
    for day in chosen:
        profile = WEEKEND_HOURS if day.weekday() >= 5 else WEEKDAY_HOURS
        hours = range(TODAY_CUTOFF_HOUR) if day == today else range(24)
        hour = rng.choices(list(hours), weights=[profile[h] for h in hours])[0]
        local = datetime.combine(day, time(hour, rng.randrange(60), rng.randrange(60)))
        arrivals.append(to_eastern(local))
    arrivals.sort()
    return arrivals
