from __future__ import annotations

from datetime import date, timedelta

from opentrainer.analysis.planning import generator as g


def _plan(b_races=None):
    return g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                        vdot=53.0, current_ctl=50.0, weekly_hours=7.0, b_races=b_races)


def test_b_race_inserts_race_and_freshening():
    bdate = date(2026, 3, 15)
    draft = _plan(b_races=[bdate])
    by = {w.date: w for w in draft.workouts}
    assert by[bdate].workout_type == "race"
    assert by[bdate - timedelta(days=1)].workout_type in ("easy", "rest")
    assert by[bdate + timedelta(days=1)].workout_type in ("recovery", "rest")


def test_macro_and_count_unchanged():
    bdate = date(2026, 3, 15)
    base = _plan()
    draft = _plan(b_races=[bdate])
    assert len(draft.workouts) == len(base.workouts)
    assert [p.phase_type for p in draft.phases] == [p.phase_type for p in base.phases]
    assert draft.race_date == date(2026, 7, 1)


def test_out_of_range_b_race_ignored():
    base = _plan()
    draft = _plan(b_races=[date(2027, 1, 1)])
    assert [w.workout_type for w in draft.workouts] == [w.workout_type for w in base.workouts]
