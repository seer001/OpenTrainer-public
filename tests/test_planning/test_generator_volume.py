"""Weekly volume is sized to the time budget (not ~1/7 of it) with humane floors."""
from __future__ import annotations

from datetime import date, timedelta

from opentrainer.analysis.planning import generator as g


def _weeks(draft):
    """Group workouts into Mon-anchored weeks → list of (total_s, [workouts])."""
    out = []
    start = min(w.date for w in draft.workouts)
    for wk in range((draft.race_date - start).days // 7 + 1):
        ws = start + timedelta(days=7 * wk)
        wkw = [w for w in draft.workouts if ws <= w.date < ws + timedelta(days=7)]
        if wkw:
            out.append((sum(w.target_duration_s for w in wkw), wkw))
    return out


def test_some_week_fills_the_time_budget():
    # Old bug: a CTL-80, 6 h-budget plan produced ~1.9 h weeks. A real week must
    # approach the budget.
    draft = g.build_plan("road_run", "10k", date(2026, 1, 1), date(2026, 4, 23),
                         vdot=50.0, current_ctl=80.0, weekly_hours=6.0)
    peak_week_s = max(tot for tot, _ in _weeks(draft))
    assert peak_week_s >= 0.8 * 6 * 3600


def test_no_junk_short_sessions():
    # Two rules, not one. An easy run has a floor; a quality session is judged on
    # its MAIN SET, because judging a 24-minute interval session by the easy
    # floor deletes every quality session an athlete with little time could do
    # (ADR-0012).
    from opentrainer.analysis import constants as C
    from opentrainer.analysis.planning import distribution as D

    draft = g.build_plan("road_run", "10k", date(2026, 1, 1), date(2026, 4, 23),
                         vdot=50.0, current_ctl=25.0, weekly_hours=6.0)
    for w in draft.workouts:
        if w.workout_type in ("rest", "race"):
            continue
        minutes = w.target_duration_s / 60.0
        if D.zone_of(w.workout_type) == "z1":
            assert minutes >= C.PROFILE_SESSION_FLOOR_MIN - 1, (
                f"{w.date} {w.workout_type} only {minutes:.1f} min"
            )
        else:
            main = (
                minutes
                - w.prescription.get("warmup_min", 0)
                - w.prescription.get("cooldown_min", 0)
            )
            assert main >= C.QUALITY_MAIN_MIN_MINUTES - 1, (
                f"{w.date} {w.workout_type} main set only {main:.1f} min"
            )


def test_a_tight_budget_still_yields_a_long_run_and_quality_work():
    # The invariant survives the rewrite: cutting time cuts frequency, not the
    # two sessions that carry the block.
    draft = g.build_plan("road_run", "10k", date(2026, 1, 1), date(2026, 4, 23),
                         vdot=50.0, current_ctl=80.0, weekly_hours=3.0)
    quality = {"tempo", "cruise", "vo2", "reps", "sweetspot", "threshold", "climb"}
    normal = [w for w in draft.weeks if w.week_kind == "normal"]
    assert normal
    for week in normal:
        types = [
            w.workout_type
            for w in draft.workouts
            if week.week_start <= w.date < week.week_start + timedelta(days=7)
        ]
        assert "long" in types, f"week {week.index + 1}: {types}"
        assert any(t in quality for t in types), f"week {week.index + 1}: {types}"


def test_no_week_exceeds_the_time_the_athlete_said_they_have():
    draft = g.build_plan("road_run", "10k", date(2026, 1, 1), date(2026, 4, 23),
                         vdot=50.0, current_ctl=80.0, weekly_hours=3.0)
    for week in draft.weeks:
        assert week.scheduled_min <= 3 * 60 + 1e-6, f"week {week.index + 1}"


def test_a_deload_week_is_lighter_in_both_minutes_and_load():
    # A recovery week that is also the longest week of the block reads wrong.
    draft = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                         vdot=53.0, current_ctl=60.0, weekly_hours=8.0)
    by_index = {w.index: w for w in draft.weeks}
    deloads = [w for w in draft.weeks if w.week_kind == "deload" and w.index > 0]
    assert deloads
    for week in deloads:
        previous = by_index[week.index - 1]
        assert week.scheduled_min < previous.scheduled_min
        assert week.load < previous.load
