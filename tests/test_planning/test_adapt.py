"""Adaptation engine: continuous, decayed, and honest about what it cannot measure.

Most of these are regressions against the four-switch version, which could not
express degree or duration, applied today's state uniformly across a fourteen-day
horizon, and left the prescription describing the session it had just replaced.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import adapt, library
from opentrainer.analysis.planning import generator as g


def _plan_and_upcoming():
    draft = g.build_plan(
        "road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
        vdot=53.0, current_ctl=50.0, weekly_hours=7.0,
    )
    build = next(p for p in draft.phases if p.phase_type == "build")
    upcoming = [w for w in draft.workouts if build.start_date <= w.date < build.end_date][:14]
    return build, upcoming


def _state(day: date, **kw):
    base = dict(
        day=day, readiness_band="green", readiness_score=0.8, ctl=50.0, atl=45.0,
        tsb=5.0, ctl_vs_plan=0.0, adherence_7d=1.0, hrv_trend=0.0, sleep_debt_h=0.0,
    )
    base.update(kw)
    return adapt.AthleteState(**base)


def _adapt(**kw):
    phase, upcoming = _plan_and_upcoming()
    state = _state(upcoming[0].date, **kw)
    return phase, upcoming, state, adapt.adapt_upcoming(phase, upcoming, state)


# --- the scale is continuous ----------------------------------------------------


def test_a_worse_day_cuts_more_than_a_slightly_bad_one():
    # The old engine had one "suppressed" branch: down a little and down a lot
    # produced identical output.
    mild = adapt.readiness_scale(_state(date(2026, 3, 1), readiness_score=-0.5))[0]
    severe = adapt.readiness_scale(
        _state(date(2026, 3, 1), readiness_band="red", readiness_score=-2.5, hrv_trend=-2.0)
    )[0]
    assert 1.0 > mild > severe


def test_the_scale_stays_inside_its_declared_band():
    worst = adapt.readiness_scale(
        _state(
            date(2026, 3, 1), readiness_band="red", readiness_score=-9.0,
            hrv_trend=-9.0, tsb=-99.0, sleep_debt_h=99.0,
        )
    )[0]
    best = adapt.readiness_scale(
        _state(date(2026, 3, 1), tsb=30.0, adherence_7d=1.0, ctl_vs_plan=0.5)
    )[0]
    assert worst == pytest.approx(C.ADAPT_SCALE_MIN)
    assert best == pytest.approx(C.ADAPT_SCALE_MAX)


def test_no_recovery_data_leaves_the_plan_alone():
    # Absent data is a reason not to act, never a reason to cut.
    scale, drivers = adapt.readiness_scale(_state(date(2026, 3, 1), readiness_band="unknown"))
    assert scale == 1.0
    assert "no_current_recovery_data" in drivers


def test_each_signal_names_itself_when_it_bites():
    _, drivers = adapt.readiness_scale(
        _state(date(2026, 3, 1), readiness_score=-1.5, hrv_trend=-1.2,
               tsb=-40.0, sleep_debt_h=6.0)
    )
    assert {"readiness_below_baseline", "hrv_trending_down", "form_below_floor",
            "sleep_debt"} <= set(drivers)


# --- the effect decays across the horizon ---------------------------------------


def test_today_takes_the_whole_adjustment_and_three_days_out_takes_little():
    # HRV supports modulating a session, not rebuilding a plan.
    assert adapt.decay(0.6, 0) == pytest.approx(0.6)
    assert adapt.decay(0.6, 3) > 0.9
    assert adapt.decay(0.6, 1) < adapt.decay(0.6, 2) < adapt.decay(0.6, 3)


def test_decay_converges_to_leaving_the_session_alone():
    assert adapt.decay(0.6, 14) == pytest.approx(1.0, abs=0.01)
    assert adapt.decay(1.1, 14) == pytest.approx(1.0, abs=0.01)


def test_a_bad_day_does_not_rewrite_a_session_two_weeks_out():
    _, upcoming, _, adjustment = _adapt(
        readiness_band="red", readiness_score=-2.5, hrv_trend=-2.0, tsb=-40.0
    )
    near = next(m for m in adjustment.modulations if m.days_ahead == 0)
    far = max(adjustment.modulations, key=lambda m: m.days_ahead)
    assert near.scale < 0.8
    assert far.scale > 0.97


def test_workouts_beyond_the_horizon_are_not_touched():
    phase, upcoming = _plan_and_upcoming()
    state = _state(upcoming[0].date - timedelta(days=40))
    adjustment = adapt.adapt_upcoming(phase, upcoming, state)
    assert adjustment.modulations == ()
    assert adjustment.changes == []


# --- intensity ceiling ----------------------------------------------------------


def _synthetic(day: date, types: list[str]) -> list[g.Workout]:
    """Workouts placed on known days, so ceiling behaviour does not depend on
    where the generator happened to put its quality sessions."""
    out = []
    for offset, workout_type in enumerate(types):
        prescription = library.prescribe(workout_type, vdot=53.0, target_duration_s=3000.0)
        out.append(
            g.Workout(day + timedelta(days=offset), "running", workout_type,
                      prescription, prescription["target_load"], 3000.0)
        )
    return out


def test_a_hard_day_is_swapped_before_it_is_merely_shortened():
    # Trimming volume while keeping the VO2 session is not an easier day.
    day = date(2026, 3, 1)
    upcoming = _synthetic(day, ["vo2", "vo2", "easy"])
    state = _state(day, readiness_band="red", readiness_score=-2.5, hrv_trend=-2.0, tsb=-40.0)
    adjustment = adapt.adapt_upcoming(None, upcoming, state)

    swapped = [c for c in adjustment.changes if c.action == "swap_easy"]
    assert swapped
    assert all(c.to_type == "easy" for c in swapped)
    # The VO2 nearest today is the one that goes; the plan is not rebuilt.
    assert swapped[0].date == day


def test_the_same_hard_session_survives_once_it_is_far_enough_out():
    day = date(2026, 3, 1)
    upcoming = _synthetic(day, ["easy"] * 5 + ["vo2"])
    state = _state(day, readiness_band="red", readiness_score=-2.5, hrv_trend=-2.0, tsb=-40.0)
    adjustment = adapt.adapt_upcoming(None, upcoming, state)
    late = next(c for c in adjustment.changes if c.from_type == "vo2")
    assert late.action == "keep"


def test_the_ceiling_tightens_as_the_scale_falls():
    assert adapt.ceiling_for(1.0) == "z3"
    assert adapt.ceiling_for(0.85) == "z2"
    assert adapt.ceiling_for(0.65) == "z1"


def test_a_good_day_progresses_only_easy_work():
    _, _, _, adjustment = _adapt(ctl_vs_plan=0.15, tsb=12.0, adherence_7d=1.0)
    progressed = [c for c in adjustment.changes if c.action == "progress"]
    assert progressed
    assert all(c.to_type not in ("vo2", "reps", "tempo", "cruise") for c in progressed)
    assert adjustment.macro_preserved


# --- the prescription follows the change ----------------------------------------


def test_a_swapped_session_stops_describing_the_one_it_replaced():
    # The defect: a day the engine decided should be easy still read
    # "15min WU + 6x3-5min @I / equal jog".
    _, upcoming, _, adjustment = _adapt(
        readiness_band="red", readiness_score=-2.5, hrv_trend=-2.0, tsb=-40.0
    )
    revised = adapt.apply_adjustment(upcoming, adjustment, vdot=53.0)
    for workout in revised:
        if workout.workout_type == "easy":
            assert workout.prescription["type"] == "easy"
            assert "@I" not in workout.prescription["structure"]
            assert "WU" not in workout.prescription["structure"]


def test_a_trimmed_session_reports_the_load_it_now_carries():
    _, upcoming, _, adjustment = _adapt(readiness_score=-1.5, hrv_trend=-1.0)
    revised = adapt.apply_adjustment(upcoming, adjustment, vdot=53.0)
    changed = {c.date for c in adjustment.changes if c.action != "keep"}
    for before, after in zip(upcoming, revised, strict=True):
        if before.date in changed and before.workout_type != "rest":
            assert after.target_load == pytest.approx(
                after.prescription["target_load"]
            )


def test_rest_days_are_left_alone():
    _, upcoming, _, adjustment = _adapt(
        readiness_band="red", readiness_score=-2.5, tsb=-40.0
    )
    revised = adapt.apply_adjustment(upcoming, adjustment, vdot=53.0)
    for before, after in zip(upcoming, revised, strict=True):
        if before.workout_type == "rest":
            assert after == before


def test_dates_and_sports_never_move():
    _, upcoming, _, adjustment = _adapt(
        readiness_band="red", readiness_score=-2.5, tsb=-40.0
    )
    revised = adapt.apply_adjustment(upcoming, adjustment, vdot=53.0)
    assert [w.date for w in revised] == [w.date for w in upcoming]
    assert [w.sport for w in revised] == [w.sport for w in upcoming]
    assert adjustment.macro_preserved


# --- the recovery-week verdict is not taken from HRV ----------------------------


def test_a_supported_marker_can_call_a_recovery_week_on_its_own():
    verdict = adapt.week_verdict(
        _state(date(2026, 3, 1), efficiency_trend=-1.5,
               markers_available=("efficiency_factor",))
    )
    assert verdict.verdict == "recovery_week"
    assert verdict.confidence == "supported"
    assert "efficiency_declining" in verdict.signals


def test_a_short_readiness_streak_alone_cannot_call_one():
    # HRV does not reflect functional overreaching, and readiness is HRV-weighted.
    verdict = adapt.week_verdict(
        _state(date(2026, 3, 1), days_suppressed=C.ADAPT_SUPPRESSED_DAYS_SUPPORTED)
    )
    assert verdict.verdict == "normal"


def test_a_long_readiness_streak_may_call_one_but_says_it_is_unsupported():
    verdict = adapt.week_verdict(
        _state(date(2026, 3, 1), days_suppressed=C.ADAPT_SUPPRESSED_DAYS_UNSUPPORTED)
    )
    assert verdict.verdict == "recovery_week"
    assert verdict.confidence == "unsupported"


def test_the_verdict_reports_the_markers_it_could_not_compute():
    # The fixture deliberately supplies none of the supported markers.
    verdict = adapt.week_verdict(_state(date(2026, 3, 1)))
    assert set(verdict.missing_markers) == set(C.OVERREACHING_MARKERS)
    assert verdict.confidence == "unavailable"


def test_a_computable_marker_leaves_the_verdict_grounded():
    verdict = adapt.week_verdict(
        _state(date(2026, 3, 1), markers_available=("efficiency_factor",))
    )
    assert verdict.confidence == "supported"
    assert "efficiency_factor" not in verdict.missing_markers


def test_the_verdict_cites_the_evidence_that_shaped_it():
    verdict = adapt.week_verdict(_state(date(2026, 3, 1)))
    assert "roete_2021_overreaching_markers" in verdict.evidence_ids


# --- reporting ------------------------------------------------------------------


def test_a_healthy_athlete_keeps_the_menu():
    _, _, _, adjustment = _adapt()
    assert adjustment.macro_preserved
    assert all(c.action == "keep" for c in adjustment.changes)
    assert adjustment.rationale == "adaptation_on_track"


def test_the_rationale_is_a_code_the_interface_translates():
    # These reached the screen as untranslated English prose once already.
    _, _, _, adjustment = _adapt(
        readiness_band="red", readiness_score=-2.5, hrv_trend=-2.0, tsb=-40.0
    )
    assert adjustment.rationale.startswith("adaptation_")
    assert " " not in adjustment.rationale


def test_every_adjustment_cites_its_evidence():
    _, _, _, adjustment = _adapt()
    assert "hrv_guided_meta_2021" in adjustment.evidence_ids
    assert "kiely_2018_periodization" in adjustment.evidence_ids


# --- deficit and surplus age differently ----------------------------------------


def test_an_acute_deficit_fades_but_a_trend_surplus_does_not():
    # A bad night describes today. Seven days of adherence does not stop being
    # true three days from now, and decaying both together left the progression
    # path effectively dead.
    hurt = adapt.balance(_state(date(2026, 3, 1), readiness_score=-2.5, hrv_trend=-2.0))
    ahead = adapt.balance(
        _state(date(2026, 3, 1), tsb=12.0, adherence_7d=1.0, ctl_vs_plan=0.15)
    )
    assert hurt.at(0) < hurt.at(3) < hurt.at(7)
    assert ahead.at(0) == pytest.approx(ahead.at(7))


def test_a_small_adjustment_is_not_reported_as_a_change():
    # Otherwise every session in the horizon looks modified by a 2% trim.
    day = date(2026, 3, 1)
    upcoming = _synthetic(day, ["easy"] * 8)
    state = _state(day, readiness_score=-1.5, hrv_trend=-1.0)
    adjustment = adapt.adapt_upcoming(None, upcoming, state)
    far = [c for c in adjustment.changes if (c.date - day).days >= 4]
    assert far and all(c.action == "keep" for c in far)


# --- a recovery week lands on the calendar --------------------------------------


def test_a_recovery_week_verdict_changes_the_menu_rather_than_only_reporting():
    # The previous engine produced advisory output nobody could act on.
    day = date(2026, 3, 1)
    upcoming = _synthetic(day, ["vo2", "easy", "long", "tempo", "easy", "easy", "easy"])
    state = _state(
        day, readiness_band="amber", readiness_score=-0.4, efficiency_trend=-1.5,
        markers_available=("efficiency_factor",),
    )
    adjustment = adapt.adapt_upcoming(None, upcoming, state)
    assert adjustment.week.verdict == "recovery_week"
    assert adjustment.rationale == "adaptation_recovery_week"

    revised = adapt.apply_adjustment(upcoming, adjustment, vdot=53.0)
    by_type = {w.workout_type for w in revised}
    assert "vo2" not in by_type and "tempo" not in by_type
    long_before = next(w for w in upcoming if w.workout_type == "long")
    long_after = next(w for w in revised if w.workout_type == "long")
    assert long_after.target_duration_s < long_before.target_duration_s


def test_a_recovery_week_stops_at_the_end_of_the_week():
    # It is a recovery WEEK, not a recovery fortnight.
    day = date(2026, 3, 1)
    upcoming = _synthetic(day, ["vo2"] * 12)
    state = _state(
        day, readiness_band="amber", readiness_score=-0.4, efficiency_trend=-1.5,
        markers_available=("efficiency_factor",),
    )
    adjustment = adapt.adapt_upcoming(None, upcoming, state)
    revised = adapt.apply_adjustment(upcoming, adjustment, vdot=53.0)
    assert all(w.workout_type == "easy" for w in revised if (w.date - day).days < 7)
    assert any(w.workout_type == "vo2" for w in revised if (w.date - day).days >= 7)


def test_a_recovery_week_leaves_the_dates_and_the_macrocycle_alone():
    day = date(2026, 3, 1)
    upcoming = _synthetic(day, ["vo2", "long", "easy"])
    state = _state(
        day, readiness_band="amber", readiness_score=-0.4, efficiency_trend=-1.5,
        markers_available=("efficiency_factor",),
    )
    adjustment = adapt.adapt_upcoming(None, upcoming, state)
    revised = adapt.apply_adjustment(upcoming, adjustment, vdot=53.0)
    assert [w.date for w in revised] == [w.date for w in upcoming]
    assert adjustment.macro_preserved
