from __future__ import annotations

from datetime import date

from opentrainer.analysis.planning import generator as g


def test_cycling_plan_is_power_based():
    draft = g.build_plan("cycling", "ftp", date(2026, 1, 1), date(2026, 5, 1),
                         vdot=53.0, current_ctl=50.0, weekly_hours=7.0, ftp=211.0)
    assert draft.workouts
    assert all(w.sport == "cycling" for w in draft.workouts)
    quality = {w.workout_type for w in draft.workouts
               if w.workout_type in ("sweetspot", "threshold", "vo2")}
    assert quality
    assert all("target_watts" in w.prescription for w in draft.workouts)
    assert all(w.target_load == w.target_load for w in draft.workouts)


def test_trail_plan_sport():
    draft = g.build_plan("trail", "trail_long", date(2026, 1, 1), date(2026, 5, 1),
                         vdot=53.0, current_ctl=50.0, weekly_hours=7.0)
    assert all(w.sport == "trail_running" for w in draft.workouts)


def test_running_plan_unchanged():
    draft = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                         vdot=53.0, current_ctl=50.0, weekly_hours=7.0)
    assert all(w.sport == "running" for w in draft.workouts)
    qtypes = {w.workout_type for w in draft.workouts}
    assert "tempo" in qtypes
    assert "target_watts" not in draft.workouts[1].prescription
