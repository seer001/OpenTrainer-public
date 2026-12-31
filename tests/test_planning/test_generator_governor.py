from __future__ import annotations

from datetime import date, timedelta

from opentrainer.analysis.planning import generator as g
from opentrainer.analysis.planning import library


def test_duration_for_load_inverts_estimate():
    secs = library.duration_for_load("tempo", 50.0)
    assert library.estimate_load("tempo", secs) == 50.0


def _wk1_base_load(draft):
    b = next(p for p in draft.phases if p.phase_type == "base")
    return sum(w.target_load for w in draft.workouts
               if b.start_date <= w.date < b.start_date + timedelta(days=7))


def test_weekly_volume_responds_to_available_time_not_to_ctl():
    # ADR-0012 inverted this. Load is an OUTPUT now: the week is sized by the
    # time the athlete has, and CTL no longer decides how long a week is. The
    # old contract — CTL sizes the week — is what collapsed to a constant
    # whenever the time budget was small.
    lo_ctl = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                          vdot=53.0, current_ctl=30.0, weekly_hours=15.0)
    hi_ctl = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                          vdot=53.0, current_ctl=90.0, weekly_hours=15.0)
    assert _wk1_base_load(hi_ctl) == _wk1_base_load(lo_ctl)

    little_time = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                               vdot=53.0, current_ctl=60.0, weekly_hours=5.0)
    lots_of_time = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                                vdot=53.0, current_ctl=60.0, weekly_hours=12.0)
    assert _wk1_base_load(lots_of_time) > _wk1_base_load(little_time)


def test_a_stated_hour_figure_is_a_ceiling_not_a_starting_point():
    # Treating it as a baseline to grow from gave a 15-hour athlete a 22-hour
    # week by week six — headroom they never claimed.
    draft = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                         vdot=53.0, current_ctl=60.0, weekly_hours=10.0)
    assert draft.weeks
    assert draft.weeks[0].budget_min < 10 * 60
    assert max(w.budget_min for w in draft.weeks) <= 10 * 60 + 1e-6


def test_a_plan_that_plateaus_says_so():
    draft = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                         vdot=53.0, current_ctl=60.0, weekly_hours=10.0)
    assert any("ceiling" in warning for warning in draft.warnings)


def test_phase_targets_persisted_nonzero():
    d = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                     vdot=53.0, current_ctl=50.0, weekly_hours=8.0)
    assert all(p.target_weekly_load > 0
               for p in d.phases if p.phase_type in ("base", "build", "peak"))
