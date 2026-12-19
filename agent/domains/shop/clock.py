"""The shop's calendar: what "today" is, and how business days are counted.

"Today" for the shop is a fixed date, ``SHOP_TODAY``, not the computer's clock. Every date in
the generated database is placed relative to it, and the database records it in its ``meta``
table under the key ``today``. Anything that needs "today" for the shop (the tools in Phase 2,
the golden set in Phase 3) must read it from there, never from ``date.today()``. This is what
keeps a test such as "this order is past the return window" true no matter when it runs.

To build data for a different "today", pass ``--today YYYY-MM-DD`` to the build command. The
hand-made awkward cases are defined for the default date only, so the build refuses any other
date unless ``--no-awkward-cases`` is also given.
"""

from __future__ import annotations

from datetime import date, timedelta

# Thursday 5 November 2026.
SHOP_TODAY = date(2026, 11, 5)

# Days the shop does not dispatch, carriers do not deliver, and support is closed.
# Names are in policy.md section 9. Observed dates are used when the holiday falls on a weekend.
SHOP_HOLIDAYS: frozenset[date] = frozenset(
    {
        date(2025, 1, 1),  # New Year's Day
        date(2025, 5, 26),  # Memorial Day
        date(2025, 7, 4),  # Independence Day
        date(2025, 9, 1),  # Labor Day
        date(2025, 11, 27),  # Thanksgiving Day
        date(2025, 12, 25),  # Christmas Day
        date(2026, 1, 1),  # New Year's Day
        date(2026, 5, 25),  # Memorial Day
        date(2026, 7, 3),  # Independence Day (observed; 4 July is a Saturday)
        date(2026, 9, 7),  # Labor Day
        date(2026, 11, 26),  # Thanksgiving Day
        date(2026, 12, 25),  # Christmas Day
    }
)


def is_business_day(day: date) -> bool:
    """Monday to Friday, excluding shop holidays."""
    return day.weekday() < 5 and day not in SHOP_HOLIDAYS


def add_business_days(start: date, days: int) -> date:
    """The date ``days`` business days after ``start``. ``start`` itself is not counted."""
    if days < 0:
        raise ValueError("days must be zero or more")
    current = start
    remaining = days
    while remaining:
        current += timedelta(days=1)
        if is_business_day(current):
            remaining -= 1
    return current


def business_days_between(start: date, end: date) -> int:
    """Business days after ``start`` up to and including ``end``. Zero if ``end <= start``."""
    count = 0
    current = start
    while current < end:
        current += timedelta(days=1)
        if is_business_day(current):
            count += 1
    return count
