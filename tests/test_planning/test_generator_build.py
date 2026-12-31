from __future__ import annotations

from datetime import date

from opentrainer.analysis.planning import generator as g


def test_microcycle_has_long_and_quality():
    phases, _ = g.plan_phases("10k", date(2026, 1, 1), date(2026, 5, 1))
    build = next(p for p in phases if p.phase_type == "build")
    wk = g.weekly_microcycle(build, week_index=0, vdot=53.0, weekly_hours=6.0,
                             target_load=350.0)
    types = [w.workout_type for w in wk]
    assert "long" in types
    assert any(t in ("tempo", "cruise", "vo2", "reps") for t in types)
    assert len(wk) == 7
    hard = [i for i, w in enumerate(wk)
            if w.workout_type in ("tempo", "cruise", "vo2", "reps")]
    assert all(b - a >= 2 for a, b in zip(hard, hard[1:], strict=False))


def test_build_plan_full_marathon():
    draft = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                         vdot=53.0, current_ctl=50.0, weekly_hours=7.0)
    assert draft.phases and draft.workouts
    assert all(w.date <= date(2026, 7, 1) for w in draft.workouts)
    assert max(w.date for w in draft.workouts) == date(2026, 7, 1)
    assert all(w.prescription for w in draft.workouts)
    assert all(w.target_load == w.target_load for w in draft.workouts)  # no NaN
    assert draft.race_date == date(2026, 7, 1)


def test_build_plan_warns_on_short_horizon():
    draft = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 3, 1),
                         vdot=53.0, current_ctl=50.0, weekly_hours=7.0)
    assert draft.warnings
