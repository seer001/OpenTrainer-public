"""Where a week starts, in one place.

Every view that groups training by week — the weekly volume chart, the report
trends, the weekly report, the statistics page — has to agree on which day a
week begins, and the athlete gets to choose. Before this the answer was written
into each caller: ISO weeks in `reports`, a `W-SUN` resample in `load`, a
`today - today.weekday()` anchor in `statistics`. Three spellings of the same
convention is three places to forget.

Deliberately parameter-driven rather than preference-reading. The analysis core
does not open the database or know what a preference is; the API layer resolves
the athlete's choice and passes it down, the same way the VO2max correction
factor reaches `metrics`.

**Training-plan scheduling is not covered by this.** `schedule.build_week` adds a
`DayCapacity.weekday` index (0 = Monday) straight onto its week start, and the
routine's cycle anchor counts weeks from a fixed Monday. Those weeks stay
Monday-based whatever the athlete picks for viewing, and the interface says so.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

WeekStart = Literal["monday", "sunday"]
DEFAULT_WEEK_START: WeekStart = "monday"

# Weekday index (Monday = 0, matching `date.weekday()`) each convention starts on.
_START_INDEX: dict[str, int] = {"monday": 0, "sunday": 6}
# pandas resample/date_range anchors name the day a period ENDS on.
_END_FREQ: dict[str, str] = {"monday": "W-SUN", "sunday": "W-SAT"}


def normalize(value: str | None) -> WeekStart:
    """Coerce a stored or requested value; anything unknown falls back.

    A view must never fail to render because a preference holds a value this
    build does not know about.
    """
    return "sunday" if value == "sunday" else "monday"


def week_start_of(day: date, week_start: WeekStart = DEFAULT_WEEK_START) -> date:
    """The first day of the week containing ``day``."""
    offset = (day.weekday() - _START_INDEX[normalize(week_start)]) % 7
    return day - timedelta(days=offset)


def week_end_of(day: date, week_start: WeekStart = DEFAULT_WEEK_START) -> date:
    return week_start_of(day, week_start) + timedelta(days=6)


def week_key(day: date, week_start: WeekStart = DEFAULT_WEEK_START) -> str:
    """Stable identifier for a week: the ISO date it starts on.

    Not the ISO week number. `2026-W35` is defined against Monday, so under a
    Sunday-start convention the number names a different span than the one being
    reported — a label that is wrong in exactly the case the setting exists for.
    A start date is unambiguous under both.
    """
    return week_start_of(day, week_start).isoformat()


def week_end_freq(week_start: WeekStart = DEFAULT_WEEK_START) -> str:
    """pandas offset alias for weeks under this convention (anchored on the end)."""
    return _END_FREQ[normalize(week_start)]


def weekday_order(week_start: WeekStart = DEFAULT_WEEK_START) -> tuple[int, ...]:
    """`date.weekday()` values in display order for this convention."""
    start = _START_INDEX[normalize(week_start)]
    return tuple((start + offset) % 7 for offset in range(7))


def week_starts(
    end: date, weeks: int, week_start: WeekStart = DEFAULT_WEEK_START
) -> list[date]:
    """The starts of the ``weeks`` weeks ending with the one containing ``end``.

    Oldest first, and every week in the span is present — including the ones the
    athlete did nothing in. A window that silently omits empty weeks turns a
    fortnight off into a shorter chart rather than into two empty bars.
    """
    last = week_start_of(end, week_start)
    return [last - timedelta(days=7 * offset) for offset in range(max(1, weeks) - 1, -1, -1)]
