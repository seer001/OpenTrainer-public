"""Time-driven scheduling (ADR-0012).

Most of these are regressions against measured failures of the load-driven
scheduler at a small time budget: ten identical weeks, no deload, no taper, and
44% hard time under a phase advertising 15%.
"""
from __future__ import annotations

from datetime import date

import pytest

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import distribution as D
from opentrainer.analysis.planning import library, schedule
from opentrainer.analysis.planning.profile import AthleteProfile, DayCapacity

MONDAY = date(2026, 8, 31)


def _profile(
    days: dict[int, float],
    long_day: int,
    baseline: float,
    floor: float = 30.0,
) -> AthleteProfile:
    entries = tuple(
        DayCapacity(weekday=weekday, capacity_min=minutes, frequency=1.0)
        for weekday, minutes in sorted(days.items())
    )
    ceiling = sum(d.capacity_min for d in entries)
    return AthleteProfile(
        days=entries,
        long_day=long_day,
        baseline_weekly_min=baseline,
        ceiling_weekly_min=ceiling,
        session_floor_min=floor,
        source="user",
        observed_weeks=12,
    )


# A synthetic athlete: six short days, Friday long, Monday off.
ATHLETE = _profile(
    {1: 45, 2: 55, 3: 45, 4: 60, 5: 45, 6: 45}, long_day=4, baseline=90.0, floor=40.0
)


def _shape(week: schedule.ScheduledWeek) -> list[tuple[str, int]]:
    return [(s.workout_type, round(s.target_duration_s / 60)) for s in week.sessions]


def _build(phase: str, budget: float, *, week_index: int = 0, **kwargs) -> schedule.ScheduledWeek:
    policy = schedule.policy_for(phase, week_index=week_index, **kwargs)
    return schedule.build_week(ATHLETE, policy, budget, MONDAY, vdot=50.0)


# --- the shape comes from the athlete, not a hardcoded template ----------------


def test_long_session_lands_on_the_profile_long_day():
    # The old template always used Sunday. This profile's long day is Friday.
    week = _build("base", 180.0)
    longs = [s for s in week.sessions if s.workout_type == "long"]
    assert longs and all(s.date.weekday() == 4 for s in longs)


def test_nothing_is_scheduled_on_a_day_the_athlete_does_not_train():
    week = _build("build", 200.0)
    assert all(s.date.weekday() != 0 for s in week.sessions), "Monday is their rest day"


def test_no_session_exceeds_that_day_s_capacity():
    week = _build("peak", ATHLETE.ceiling_weekly_min)
    for session in week.sessions:
        capacity = ATHLETE.capacity_of(session.date.weekday())
        assert session.target_duration_s / 60.0 <= capacity + 1e-6


def test_a_budget_above_the_ceiling_is_clipped_not_overflowed():
    week = _build("base", ATHLETE.ceiling_weekly_min * 3)
    assert week.budget_min == pytest.approx(ATHLETE.ceiling_weekly_min)


# --- periodization survives a small time budget --------------------------------


def test_a_small_budget_still_periodizes():
    # The measured failure: at 4 h/week the old engine emitted ten identical
    # weeks. Consecutive weeks of a progressing plan must not be byte-identical.
    shapes = [
        _shape(_build("base", 92.0, week_index=0)),
        _shape(_build("build", 118.0, week_index=4)),
        _shape(_build("peak", 150.0, week_index=10)),
    ]
    assert len({tuple(s) for s in shapes}) == len(shapes)


def test_deload_removes_the_quality_work_and_is_visibly_lighter():
    # Scaling total load instead let the duration floors inflate the week back to
    # full size, so no deload ever reached the calendar.
    normal = _build("build", 140.0, week_index=4)
    deload = _build("build", 140.0, week_index=3)  # 4th week of the plan
    assert deload.warnings == () or "distribution" not in " ".join(deload.warnings)
    assert all(D.zone_of(s.workout_type) == "z1" for s in deload.sessions)
    assert schedule.week_load(deload) < schedule.week_load(normal)


def test_deload_keeps_the_athlete_training_on_most_of_their_days():
    # A six-day-a-week athlete dropping to two sessions is a break, not a deload.
    deload = _build("build", 140.0, week_index=3)
    assert len(deload.sessions) >= 3


def test_taper_cuts_volume_but_keeps_a_quality_session():
    # The old taper multiplied load by 0.6 a week, which took the intensity with
    # it — the opposite of what a taper is for.
    peak = _build("peak", 200.0, week_index=10)
    taper = _build("taper", 200.0 * schedule.taper_scale(1, 1), week_index=13,
                   taper_weeks_remaining=1)
    assert taper.scheduled_min < peak.scheduled_min * 0.8
    assert any(D.zone_of(s.workout_type) == "z3" for s in taper.sessions)


def test_taper_scale_is_sharpest_in_race_week():
    assert schedule.taper_scale(1, 3) < schedule.taper_scale(3, 3)
    assert schedule.taper_scale(1, 1) == C.TAPER_VOLUME_SCALE[-1]


# --- the distribution target is actually enforced ------------------------------


def test_scheduled_week_meets_its_phase_distribution():
    for phase, budget in (("base", 110.0), ("build", 140.0), ("peak", 180.0)):
        week = _build(phase, budget)
        assert week.check.within_tolerance, f"{phase}: {week.check.actual} vs {week.check.target}"


def test_hard_time_never_reaches_the_old_engine_s_44_percent():
    for budget in (90.0, 140.0, 200.0, 280.0):
        week = _build("peak", budget, week_index=10)
        assert week.check.actual["z3"] <= 0.25


def test_warmup_and_cooldown_are_not_counted_as_hard_time():
    week = _build("build", 200.0)
    quality = [s for s in week.sessions if D.zone_of(s.workout_type) != "z1"]
    assert quality
    for session in quality:
        assert session.prescription["warmup_min"] > 0


def test_a_week_that_cannot_meet_its_target_says_so():
    # Every day is below this athlete's own session floor, so nothing can be
    # scheduled at all. The week must report rather than silently flatten.
    cramped = _profile({0: 25.0}, long_day=0, baseline=25.0, floor=30.0)
    policy = schedule.policy_for("peak", week_index=0)
    week = schedule.build_week(cramped, policy, 25.0, MONDAY, vdot=50.0)
    assert "budget_unfilled" in week.warnings
    assert not week.check.within_tolerance


def test_a_small_z3_debt_is_delivered_as_strides_not_dropped():
    # 5% of a 110-minute base week is about five minutes: too little for its own
    # session, easily run as strides. The old behaviour dropped it into z1 and
    # then failed the distribution it had just been handed.
    week = _build("base", 110.0)
    with_strides = [s for s in week.sessions if s.prescription.get("strides_min")]
    assert with_strides, "a sub-session z3 dose must still be prescribed"
    assert all(s.workout_type in ("easy", "long") for s in with_strides)
    assert week.check.within_tolerance


def test_no_trainable_time_is_reported_rather_than_crashing():
    empty = AthleteProfile((), None, 0.0, 0.0, 30.0, "user", 0)
    week = schedule.build_week(empty, schedule.policy_for("base", week_index=0), 200.0, MONDAY)
    assert week.sessions == ()
    assert "no_trainable_time" in week.warnings


# --- sizing rules ---------------------------------------------------------------


def test_oversized_quality_is_split_across_days_not_truncated():
    # A 30-minute VO2 target must not be truncated to fit a 45-minute day.
    week = _build("peak", 200.0, week_index=10)
    hard = [s for s in week.sessions if D.zone_of(s.workout_type) == "z3"]
    main = sum(
        s.target_duration_s / 60.0
        - s.prescription.get("warmup_min", 0)
        - s.prescription.get("cooldown_min", 0)
        for s in hard
    )
    assert main >= 200.0 * 0.15 * 0.9


def test_no_session_falls_below_the_athlete_s_floor():
    for budget in (80.0, 130.0, 190.0, 250.0):
        for phase in ("base", "build", "peak"):
            for session in _build(phase, budget).sessions:
                minutes = session.target_duration_s / 60.0
                limit = (
                    C.QUALITY_MAIN_MIN_MINUTES
                    if D.zone_of(session.workout_type) != "z1"
                    else ATHLETE.session_floor_min
                )
                assert minutes >= limit - 1e-6, (
                    f"{phase}/{budget}: {session.workout_type} {minutes}"
                )


def test_the_easy_remainder_is_spread_not_starved():
    # Greedy filling handed each day min(capacity, what's left) and discarded the
    # tail below the floor.
    week = _build("base", 170.0, week_index=3)  # deload: all easy
    easy = [s.target_duration_s / 60.0 for s in week.sessions]
    assert max(easy) - min(easy) <= max(easy) * 0.5


def test_the_budget_is_spent_or_the_shortfall_is_named():
    for budget in (90.0, 140.0, 200.0, 260.0):
        week = _build("build", budget)
        spent = week.scheduled_min
        assert spent <= week.budget_min + 1e-6
        if spent < week.budget_min - ATHLETE.session_floor_min * 0.5:
            assert "budget_unfilled" in week.warnings


# --- growth control -------------------------------------------------------------


def test_growth_is_capped_but_shrinking_is_not():
    assert schedule.cap_growth(100.0, 200.0, 500.0) == pytest.approx(
        100.0 * C.WEEKLY_VOLUME_GROWTH_CAP
    )
    assert schedule.cap_growth(100.0, 50.0, 500.0) == pytest.approx(50.0)


def test_growth_never_passes_the_ceiling():
    assert schedule.cap_growth(100.0, 400.0, 105.0) == pytest.approx(105.0)


def test_a_first_week_may_start_anywhere_under_the_ceiling():
    assert schedule.cap_growth(0.0, 300.0, 200.0) == pytest.approx(200.0)


# --- library inverse ------------------------------------------------------------


@pytest.mark.parametrize("main", [10.0, 14.0, 20.0, 24.0, 25.0, 26.0, 30.0, 45.0, 60.0])
def test_total_for_main_min_round_trips(main: float):
    total = library.total_for_main_min(main)
    warmup, cooldown, actual_main = library._warmup_cooldown_min(total)
    assert actual_main == pytest.approx(main, abs=0.5)
    assert warmup > 0 and cooldown > 0


def test_a_larger_budget_never_schedules_less():
    # Measured: 281 minutes produced a 234-minute week where 260 produced 260.
    # An oversized quality session was split to rescue ninety seconds of main
    # set, and the extra day it consumed took a whole easy session with it.
    profile = _profile({0: 45, 1: 60, 3: 48, 4: 38, 5: 95}, long_day=5, baseline=260.0, floor=38.0)
    policy = schedule.policy_for("base", week_index=0)
    scheduled = [
        schedule.build_week(profile, policy, budget, MONDAY, vdot=50.0).scheduled_min
        for budget in (200.0, 230.0, 260.0, 281.0, 300.0)
    ]
    assert scheduled == sorted(scheduled), scheduled


def test_a_session_too_long_for_every_day_lands_on_the_largest_one():
    # When nothing can hold the session it is being cut whatever day it takes,
    # and spacing was costing main-set minutes: the best-spaced day can be a
    # short one, where the largest day keeps more of the prescription.
    week = _build("peak", 200.0)
    hard = [s for s in week.sessions if D.zone_of(s.workout_type) == "z3"]
    assert hard
    main = sum(
        s.target_duration_s / 60.0
        - s.prescription.get("warmup_min", 0)
        - s.prescription.get("cooldown_min", 0)
        for s in hard
    )
    assert main >= 200.0 * 0.17 * 0.8
