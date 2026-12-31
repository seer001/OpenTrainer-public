"""Trainable-time inference: two numbers, not one (ADR-0012 §1)."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from opentrainer.analysis.planning import profile as P

AS_OF = date(2026, 8, 26)  # a Wednesday


def _history(rows: list[tuple[date, str, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"local_date": d, "sport": sport, "duration_s": minutes * 60.0}
            for d, sport, minutes in rows
        ]
    )


def _weekly(pattern: dict[int, tuple[str, float]], weeks: int = 12) -> pd.DataFrame:
    """Repeat a {weekday: (sport, minutes)} pattern backwards for `weeks` weeks."""
    monday = AS_OF - timedelta(days=AS_OF.weekday())
    rows = [
        (monday - timedelta(weeks=w) + timedelta(days=weekday), sport, minutes)
        for w in range(weeks)
        for weekday, (sport, minutes) in pattern.items()
    ]
    return _history(rows)


def test_no_history_falls_back_to_a_labelled_default():
    empty = pd.DataFrame(columns=["local_date", "sport", "duration_s"])
    inferred = P.infer_profile(empty, AS_OF)
    assert inferred.source == "default"
    assert inferred.days and inferred.long_day in inferred.weekdays


def test_windows_come_from_all_sports_but_the_baseline_from_the_primary():
    # Inferring windows from the primary sport alone loses days spent on other
    # sports and can pick the wrong long day. Cross-training is evidence about
    # WHEN an athlete can train even though the plan will not schedule it.
    history = _weekly(
        {
            0: ("running", 40),
            2: ("indoor_cycling", 60),
            5: ("running", 90),
        }
    )
    inferred = P.infer_profile(history, AS_OF, primary_sports=frozenset({"running"}))
    assert 2 in inferred.weekdays, "a cycling-only day is still a trainable window"
    assert inferred.long_day == 5
    # Baseline counts running only: 40 + 90 minutes.
    assert inferred.baseline_weekly_min == pytest.approx(130.0)
    # The ceiling counts every window, so the plan has room to grow into.
    assert inferred.ceiling_weekly_min == pytest.approx(190.0)


def test_rare_days_are_not_trainable_windows():
    history = _weekly({0: ("running", 45), 1: ("running", 45)})
    # One single Thursday in twelve weeks must not become a weekly commitment.
    extra = _history([(AS_OF - timedelta(days=AS_OF.weekday()) + timedelta(days=3), "running", 45)])
    inferred = P.infer_profile(pd.concat([history, extra], ignore_index=True), AS_OF)
    assert 3 not in inferred.weekdays


def test_a_quiet_month_lowers_frequency_rather_than_being_skipped():
    # Counting only weeks WITH activities would read four weeks off as four weeks
    # of perfect attendance.
    monday = AS_OF - timedelta(days=AS_OF.weekday())
    rows = [
        (monday - timedelta(weeks=w) + timedelta(days=d), "running", 45)
        for w in range(8, 12)  # trained 8-11 weeks ago, nothing since
        for d in (0, 1, 3)
    ]
    inferred = P.infer_profile(_history(rows), AS_OF)
    # Four weeks of training spread over the eleven weeks the history spans.
    # Counting weeks-with-data would report 4 observed weeks and frequency 1.0.
    assert inferred.observed_weeks == 11
    for day in inferred.days:
        assert day.frequency <= 0.5


def test_baseline_counts_weeks_with_no_primary_training_as_zero():
    monday = AS_OF - timedelta(days=AS_OF.weekday())
    rows = [(monday - timedelta(weeks=w), "indoor_cycling", 60) for w in range(12)]
    rows += [(monday - timedelta(weeks=w) + timedelta(days=1), "running", 60) for w in range(3)]
    inferred = P.infer_profile(_history(rows), AS_OF, primary_sports=frozenset({"running"}))
    # Running happened in 3 of 12 weeks, so the median running week is zero.
    assert inferred.baseline_weekly_min == pytest.approx(0.0)


def test_session_floor_is_clamped_to_a_sane_band():
    marathoner = P.infer_profile(_weekly({d: ("running", 180) for d in range(6)}), AS_OF)
    assert marathoner.session_floor_min <= 45.0
    dabbler = P.infer_profile(_weekly({d: ("running", 5) for d in range(6)}), AS_OF)
    assert dabbler.session_floor_min >= 20.0


def test_long_day_is_the_longest_day_not_a_hardcoded_sunday():
    # The old generator always put the long run on Sunday. Here it is Saturday.
    history = _weekly(
        {0: ("running", 40), 3: ("running", 45), 5: ("running", 95), 6: ("running", 43)}
    )
    assert P.infer_profile(history, AS_OF).long_day == 5


def test_overrides_take_ownership_and_keep_the_long_day_trainable():
    inferred = P.infer_profile(_weekly({0: ("running", 40), 5: ("running", 90)}), AS_OF)
    edited = P.with_overrides(inferred, days={1: 50.0, 4: 70.0})
    assert edited.source == "user"
    assert edited.weekdays == (1, 4)
    assert edited.long_day in edited.weekdays, "a long day nobody trains on is not a long day"
    assert edited.ceiling_weekly_min == pytest.approx(120.0)


def test_overrides_keep_the_baseline_under_the_ceiling():
    inferred = P.infer_profile(_weekly({d: ("running", 60) for d in range(6)}), AS_OF)
    edited = P.with_overrides(inferred, days={0: 30.0}, baseline_weekly_min=500.0)
    assert edited.baseline_weekly_min <= edited.ceiling_weekly_min


def test_the_session_floor_never_excludes_a_day_the_athlete_trains_on():
    # A 38-minute Friday against a 40-minute floor was in the profile and
    # unschedulable: every week reported its minutes as budget it could not fill.
    history = _weekly(
        {0: ("running", 45), 1: ("running", 60), 3: ("running", 48),
         4: ("running", 38), 5: ("running", 95)}
    )
    inferred = P.infer_profile(history, AS_OF)
    assert inferred.session_floor_min <= min(d.capacity_min for d in inferred.days)
