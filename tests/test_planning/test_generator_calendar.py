from __future__ import annotations

from datetime import date

from opentrainer.analysis.planning import generator as g


def _plan(race):
    return g.build_plan("road_run", "marathon", date(2026, 1, 1), race,
                        vdot=53.0, current_ctl=50.0, weekly_hours=7.0)


def test_no_workout_after_race():
    for race in (date(2026, 4, 20), date(2026, 4, 25), date(2026, 7, 1)):
        d = _plan(race)
        assert max(w.date for w in d.workouts) == race
        assert all(w.date <= race for w in d.workouts)


def test_race_day_is_a_race():
    d = _plan(date(2026, 4, 25))
    race_wo = next(w for w in d.workouts if w.date == date(2026, 4, 25))
    assert race_wo.workout_type == "race"
