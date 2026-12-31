"""Routine training with no goal race (ADR-0013).

The menu is recomputed every day, so most of what matters here is that it says
the same thing twice: the cycle is a property of the calendar, not of the morning
the athlete opened the page.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import distribution as D
from opentrainer.analysis.planning import injury
from opentrainer.analysis.planning import philosophy as ph
from opentrainer.analysis.planning import profile as P
from opentrainer.analysis.planning import routine as R

AS_OF = date(2026, 8, 26)  # a Wednesday
# Realistic rather than tidy: an athlete whose weeks differ is the one whose
# per-day capacity and weekly baseline are actually different numbers.
PATTERN = (
    {0: 40.0, 1: 55.0, 3: 45.0, 5: 80.0},
    {0: 50.0, 1: 60.0, 3: 55.0, 4: 35.0, 5: 100.0},
    {1: 45.0, 3: 50.0, 5: 90.0},
    {0: 45.0, 1: 65.0, 3: 40.0, 4: 40.0, 5: 110.0},
)


def _history(
    weeks: int = 12, sport: str = "running", as_of: date = AS_OF
) -> pd.DataFrame:
    monday = as_of - timedelta(days=as_of.weekday())
    rows = []
    for week in range(1, weeks + 1):
        start = monday - timedelta(weeks=week)
        for weekday, minutes in PATTERN[week % len(PATTERN)].items():
            rows.append(
                {
                    "activity_id": len(rows) + 1,
                    "local_date": start + timedelta(days=weekday),
                    "sport": sport,
                    "duration_s": minutes * 60.0,
                }
            )
    return pd.DataFrame(rows)


def _menu(as_of: date = AS_OF, activities: pd.DataFrame | None = None, **kwargs) -> R.RoutineMenu:
    frame = _history(as_of=as_of) if activities is None else activities
    sport = kwargs.pop("sport", None) or R.primary_sport(frame, as_of)[0]
    profile = P.infer_profile(frame, as_of, primary_sports=R.sport_members(sport))
    realized = R.realized_weekly_minutes(frame, as_of, R.sport_members(sport))
    anchor, source = R.progression_anchor(realized, profile)
    kwargs.setdefault("anchor_min", anchor)
    kwargs.setdefault("anchor_source", source)
    return R.build_routine(
        as_of=as_of, profile=profile, sport=sport, vdot=50.0, **kwargs
    )


# --- the cycle belongs to the calendar ------------------------------------------


def test_the_same_calendar_week_is_the_same_week_whichever_day_you_look():
    monday = date(2026, 8, 31)
    seen = set()
    for offset in range(7):
        week = _menu(as_of=monday + timedelta(days=offset)).weeks[0]
        seen.add((week.week_start, week.week_kind, week.progression_step))
    assert len(seen) == 1, seen


def test_a_deload_lands_every_fourth_calendar_week():
    kinds = []
    monday = R.week_start_of(AS_OF)
    for week in range(8):
        step, deload = R.cycle_position(monday + timedelta(weeks=week))
        kinds.append("deload" if deload else f"build{step}")
    deloads = [index for index, kind in enumerate(kinds) if kind == "deload"]
    assert len(deloads) == 2
    assert deloads[1] - deloads[0] == 4
    # Three build weeks then a deload, in that order, wherever the window starts.
    assert kinds[deloads[1] - 3 : deloads[1] + 1] == [
        "build0",
        "build1",
        "build2",
        "deload",
    ]


def test_the_horizon_is_sliced_from_whole_weeks():
    menu = _menu(as_of=AS_OF, days=14)
    assert menu.sessions
    assert all(AS_OF <= s.date < AS_OF + timedelta(days=14) for s in menu.sessions)
    # Wednesday: the current week plus the two that the fortnight reaches into.
    assert [w.week_start for w in menu.weeks] == [
        R.week_start_of(AS_OF) + timedelta(weeks=w) for w in range(3)
    ]


# --- progression ----------------------------------------------------------------


def test_volume_grows_across_the_block_and_drops_in_the_deload():
    menu = _menu(days=28)
    normal = [w for w in menu.weeks if w.week_kind == "normal"]
    deload = [w for w in menu.weeks if w.week_kind == "deload"]
    assert normal and deload
    steps = {w.progression_step: w.budget_min for w in normal}
    assert steps[1] > steps[0]
    assert max(w.budget_min for w in deload) < max(steps.values())


def test_growth_never_exceeds_the_weekly_cap():
    menu = _menu(days=28)
    for week in menu.weeks:
        assert week.budget_min <= menu.anchor_min * C.WEEKLY_VOLUME_GROWTH_CAP**2 + 1e-6


def test_a_blocked_gate_holds_the_block_flat():
    flat = _menu(days=28, growth_blocked=("growth_blocked_ctl_ramp",))
    normal = [w.budget_min for w in flat.weeks if w.week_kind == "normal"]
    assert len(set(round(value, 6) for value in normal)) == 1


def test_the_anchor_is_realized_volume_not_the_inferred_baseline():
    frame = _history()
    realized = R.realized_weekly_minutes(frame, AS_OF, frozenset({"running"}))
    profile = P.infer_profile(frame, AS_OF, primary_sports=frozenset({"running"}))
    anchor, source = R.progression_anchor(realized, profile)
    assert source == "realized"
    assert anchor == pytest.approx(float(realized.median()))


def test_the_current_week_is_excluded_from_the_anchor():
    # A Tuesday would otherwise read as a week with almost no training and drop
    # the anchor every Monday morning.
    realized = R.realized_weekly_minutes(_history(), AS_OF, frozenset({"running"}))
    assert realized.index.max() < pd.Timestamp(R.week_start_of(AS_OF))


def test_a_thin_history_falls_back_to_the_baseline_and_says_so():
    thin = _history(weeks=1)
    profile = P.infer_profile(thin, AS_OF, primary_sports=frozenset({"running"}))
    realized = R.realized_weekly_minutes(thin, AS_OF, frozenset({"running"}))
    anchor, source = R.progression_anchor(realized, profile)
    assert source == "baseline"
    assert anchor == pytest.approx(profile.baseline_weekly_min)


def test_no_history_still_produces_a_menu_and_labels_the_seed():
    empty = pd.DataFrame(columns=["local_date", "sport", "duration_s"])
    menu = _menu(activities=empty)
    assert menu.sessions
    assert "profile_is_a_seed" in menu.warnings
    assert "anchor_from_baseline" in menu.warnings


# --- recovery -------------------------------------------------------------------


def test_a_fatigued_athlete_opens_on_a_recovery_week():
    menu = _menu(as_of=date(2026, 8, 31), force_recovery=True)
    assert menu.weeks[0].week_kind == "deload"
    assert all(
        D.zone_of(s.workout_type) == "z1"
        for s in menu.sessions
        if s.date < date(2026, 9, 7)
    )


def test_a_week_already_taken_easy_does_not_get_a_second_deload():
    monday = R.week_start_of(AS_OF)
    deload_week = next(
        m
        for m in (monday + timedelta(weeks=w) for w in range(4))
        if R.cycle_position(m)[1]
    )
    normal = _menu(as_of=deload_week).weeks[0]
    skipped = _menu(as_of=deload_week, skip_scheduled_deload=True).weeks[0]
    assert normal.week_kind == "deload"
    assert skipped.week_kind == "normal"


def test_only_a_real_break_cancels_the_scheduled_deload():
    # At 85% of the anchor ordinary week-to-week variation cancelled the deload
    # almost every cycle, so the threshold names a break rather than a light week.
    index = pd.date_range(end=pd.Timestamp("2026-08-17"), periods=4, freq="7D")
    assert R.deload_already_taken(pd.Series([200.0, 210.0, 205.0, 40.0], index=index), 200.0)
    assert not R.deload_already_taken(
        pd.Series([200.0, 210.0, 205.0, 150.0], index=index), 200.0
    )


def test_a_collapsed_recent_window_restarts_rather_than_scheduling_nothing():
    # Measured: a month away from cycling produced a four-minute anchor, and a
    # four-minute budget schedules nothing at all.
    profile = P.infer_profile(_history(), AS_OF, primary_sports=frozenset({"running"}))
    index = pd.date_range(end=pd.Timestamp("2026-08-17"), periods=4, freq="7D")
    anchor, source = R.progression_anchor(
        pd.Series([8.0, 0.0, 0.0, 4.0], index=index), profile
    )
    assert source == "returning"
    assert anchor == pytest.approx(profile.baseline_weekly_min * R.RETURN_SHARE)


def test_the_growth_step_never_leaves_the_build_block():
    monday = R.week_start_of(AS_OF)
    steps = [R.cycle_position(monday + timedelta(weeks=w))[0] for w in range(8)]
    assert max(steps) <= 2


# --- what the athlete is actually handed -----------------------------------------


def test_every_full_week_meets_its_own_distribution():
    menu = _menu(days=28)
    for week in menu.weeks:
        assert week.within_tolerance, (week.week_start, week.distribution)


def test_the_window_balances_all_three_zones():
    menu = _menu(as_of=date(2026, 8, 31), days=14)
    shares = menu.distribution
    assert shares["z1"] > shares["z2"] > 0
    assert shares["z3"] > 0
    assert sum(shares.values()) == pytest.approx(1.0)


def test_an_injury_ceiling_removes_the_zone_it_forbids():
    constraint = injury.InjuryConstraint(
        budget_scale=0.8,
        max_zone="z2",
        allow_long=True,
        session_cap_min=None,
        offload_sport=None,
        suspend_primary_sport=False,
        clinical_referral=False,
        reasons=("injury_caps_intensity",),
        evidence_ids=(),
    )
    menu = _menu(days=28, constraint=constraint)
    assert not [s for s in menu.sessions if D.zone_of(s.workout_type) == "z3"]


# --- which sport ------------------------------------------------------------------


def test_the_primary_sport_is_the_one_with_the_most_recent_time():
    runs = _history()
    rides = _history(sport="cycling")
    rides["duration_s"] *= 3
    rides["activity_id"] += 10_000
    chosen, shares, window = R.primary_sport(
        pd.concat([runs, rides], ignore_index=True), AS_OF
    )
    assert chosen == "cycling"
    assert shares["cycling"] > shares["running"]
    assert window == R.ANCHOR_WEEKS


def test_the_sport_follows_recent_training_not_the_whole_quarter():
    # Measured: a twelve-week window still called the athlete a cyclist a month
    # after they had stopped cycling, while the anchor measured no cycling at all
    # — a four-minute weekly budget and an empty menu.
    rides = _history(weeks=12, sport="cycling")
    rides["duration_s"] *= 3
    runs = _history(weeks=4)
    runs["activity_id"] += 10_000
    rides = rides[
        pd.to_datetime(rides["local_date"])
        < pd.Timestamp(R.week_start_of(AS_OF) - timedelta(weeks=R.ANCHOR_WEEKS))
    ]
    chosen, _, window = R.primary_sport(pd.concat([rides, runs], ignore_index=True), AS_OF)
    assert chosen == "running"
    assert window == R.ANCHOR_WEEKS


def test_a_cycling_routine_is_prescribed_in_watts():
    rides = _history(sport="cycling")
    menu = _menu(activities=rides, ftp=211.0)
    assert menu.sport == "cycling"
    assert all(
        "target_watts" in s.prescription for s in menu.sessions if s.workout_type != "rest"
    )


def test_an_empty_history_defaults_to_running_without_inventing_a_share():
    empty = pd.DataFrame(columns=["local_date", "sport", "duration_s"])
    chosen, shares, _ = R.primary_sport(empty, AS_OF)
    assert chosen == "running"
    assert set(shares.values()) == {0.0}


def test_the_philosophy_supplies_the_distribution_target():
    menu = _menu()
    assert menu.philosophy_id == ph.DEFAULT_ID
    assert menu.distribution_target == dict(ph.default().intent("base").distribution)
