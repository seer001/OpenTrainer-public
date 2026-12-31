"""Where a week starts, and what follows from it."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from opentrainer.analysis import weeks as W

SUNDAY = date(2026, 8, 30)
MONDAY = date(2026, 8, 31)
WEDNESDAY = date(2026, 8, 26)


def test_a_sunday_belongs_to_the_week_it_ends_or_the_one_it_opens():
    # The whole point of the setting: this date is in a different week under
    # each convention, and nothing else about the athlete changed.
    assert W.week_start_of(SUNDAY, "monday") == date(2026, 8, 24)
    assert W.week_start_of(SUNDAY, "sunday") == SUNDAY


def test_a_week_start_is_its_own_week_start():
    for convention, day in (("monday", MONDAY), ("sunday", SUNDAY)):
        assert W.week_start_of(day, convention) == day
        assert W.week_end_of(day, convention) == day + timedelta(days=6)


def test_every_day_of_a_week_maps_to_the_same_start():
    for convention in ("monday", "sunday"):
        start = W.week_start_of(WEDNESDAY, convention)
        starts = {
            W.week_start_of(start + timedelta(days=offset), convention)
            for offset in range(7)
        }
        assert starts == {start}


def test_the_key_is_a_date_not_an_iso_week_number():
    # ISO week numbers are defined against Monday, so under a Sunday-start
    # convention "2026-W35" would name a different span than the one reported.
    assert W.week_key(SUNDAY, "monday") == "2026-08-24"
    assert W.week_key(SUNDAY, "sunday") == "2026-08-30"


def test_week_boundaries_survive_a_year_change():
    new_year = date(2027, 1, 1)  # a Friday
    assert W.week_start_of(new_year, "monday") == date(2026, 12, 28)
    assert W.week_start_of(new_year, "sunday") == date(2026, 12, 27)


def test_pandas_anchors_name_the_day_a_week_ends():
    assert W.week_end_freq("monday") == "W-SUN"
    assert W.week_end_freq("sunday") == "W-SAT"


def test_weekday_order_starts_where_the_week_does():
    assert W.weekday_order("monday") == (0, 1, 2, 3, 4, 5, 6)
    assert W.weekday_order("sunday") == (6, 0, 1, 2, 3, 4, 5)


def test_the_window_is_contiguous_and_ends_on_the_current_week():
    starts = W.week_starts(SUNDAY, 12, "monday")
    assert len(starts) == 12
    assert starts[-1] == W.week_start_of(SUNDAY, "monday")
    gaps = {(b - a).days for a, b in zip(starts, starts[1:], strict=False)}
    assert gaps == {7}


def test_an_unknown_value_falls_back_rather_than_raising():
    # A view must not fail to render because a preference holds a value this
    # build does not know about.
    assert W.normalize("friday") == "monday"
    assert W.normalize(None) == "monday"
    assert W.week_start_of(SUNDAY, "friday") == W.week_start_of(SUNDAY, "monday")  # type: ignore[arg-type]


@pytest.mark.parametrize("convention", ["monday", "sunday"])
def test_weeks_tile_the_calendar_without_gaps_or_overlap(convention: str) -> None:
    day = date(2026, 1, 1)
    seen: set[date] = set()
    while day < date(2027, 1, 1):
        start = W.week_start_of(day, convention)  # type: ignore[arg-type]
        assert start <= day <= W.week_end_of(day, convention)  # type: ignore[arg-type]
        seen.add(start)
        day += timedelta(days=1)
    assert len(seen) >= 52
