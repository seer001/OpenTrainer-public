"""Injury guardrails and constraints.

The session-spike cap is tested as a property of every week, not as an injury
feature, because that is what the evidence makes it.
"""
from __future__ import annotations

from datetime import date

import pytest

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import distribution as D
from opentrainer.analysis.planning import injury, philosophy, schedule
from opentrainer.analysis.planning.profile import AthleteProfile, DayCapacity

MONDAY = date(2026, 8, 31)


def _profile(longest_recent: float | None = None) -> AthleteProfile:
    return AthleteProfile(
        days=tuple(
            DayCapacity(weekday=wd, capacity_min=minutes, frequency=1.0)
            for wd, minutes in ((0, 45.0), (1, 45.0), (3, 50.0), (4, 55.0), (5, 90.0), (6, 45.0))
        ),
        long_day=5,
        baseline_weekly_min=200.0,
        ceiling_weekly_min=330.0,
        session_floor_min=30.0,
        source="user",
        observed_weeks=12,
        longest_recent_min=longest_recent,
    )


def _week(profile: AthleteProfile, budget: float = 220.0, **kwargs):
    policy = schedule.policy_for("build", week_index=4, sport="running")
    return schedule.build_week(profile, policy, budget, MONDAY, vdot=46.0, **kwargs)


# --- the always-on guardrail ----------------------------------------------------


def test_session_cap_is_110_percent_of_the_recent_longest():
    assert injury.session_spike_cap(60.0) == pytest.approx(66.0)
    assert injury.session_spike_cap(60.0, factor=1.5) == pytest.approx(90.0)


def test_no_history_means_no_cap_rather_than_a_cap_of_zero():
    # An invented cap would block a returning athlete's first real session.
    assert injury.session_spike_cap(None) is None
    assert injury.session_spike_cap(0.0) is None


def test_the_cap_applies_to_a_healthy_week_too():
    # Frandsen found the single-session spike beat both ACWR and week-to-week
    # ratio, so this is a property of scheduling, not of being injured.
    capped = _week(_profile(longest_recent=50.0))
    assert all(s.target_duration_s / 60.0 <= 55.0 + 1e-6 for s in capped.sessions)
    assert "session_capped_to_recent_longest" in capped.warnings


def test_an_athlete_with_a_long_history_is_not_capped():
    free = _week(_profile(longest_recent=200.0))
    assert "session_capped_to_recent_longest" not in free.warnings


def test_the_cap_still_allows_progression():
    # 110% per session compounds; a cap that froze the athlete would be wrong.
    assert injury.session_spike_cap(60.0) > 60.0


# --- constraint construction ----------------------------------------------------


def test_no_injury_constrains_nothing():
    assert injury.constrain(injury.InjuryStatus()) is injury.UNCONSTRAINED


def test_unknown_state_or_tissue_is_rejected_at_construction():
    with pytest.raises(ValueError):
        injury.InjuryStatus(state="a_bit_sore")
    with pytest.raises(ValueError):
        injury.InjuryStatus(state="acute", tissue="soul")


def test_a_niggle_keeps_training_but_removes_the_top_zone():
    constraint = injury.constrain(injury.InjuryStatus("niggle"))
    assert constraint.budget_scale == 1.0
    assert constraint.max_zone == "z2"
    assert constraint.allow_long
    assert not constraint.permits("z3") and constraint.permits("z2")


def test_an_acute_injury_suspends_the_sport_and_offers_cross_training():
    constraint = injury.constrain(injury.InjuryStatus("acute", tissue="muscle"))
    assert constraint.suspend_primary_sport
    assert constraint.offload_sport == "cycling"
    assert constraint.clinical_referral


def test_bone_stress_gets_no_cross_training_and_a_referral():
    # Cross-training an undiagnosed bone stress injury is still loading it.
    constraint = injury.constrain(injury.InjuryStatus("acute", tissue="bone_stress"))
    assert constraint.budget_scale == 0.0
    assert constraint.offload_sport is None
    assert constraint.clinical_referral
    assert "screen_energy_availability" in constraint.reasons
    assert "mountjoy_2023_reds" in constraint.evidence_ids


def test_every_constraint_above_a_niggle_asks_for_a_clinician():
    for status in (
        injury.InjuryStatus("acute", tissue="muscle"),
        injury.InjuryStatus("acute", tissue="bone_stress"),
    ):
        assert injury.constrain(status).clinical_referral


def test_returning_scales_volume_and_returns_intensity_last():
    stages = [
        injury.constrain(injury.InjuryStatus("returning", stage=i))
        for i in range(len(injury.RETURN_STAGES))
    ]
    assert [c.budget_scale for c in stages] == list(injury.RETURN_STAGES)
    assert stages[0].max_zone == "z1"
    assert stages[-1].max_zone == "z3"
    # Volume comes back before intensity does.
    zones = [injury.ZONES.index(c.max_zone) for c in stages]
    assert zones == sorted(zones)


def test_the_long_session_only_returns_at_normal_training_volume():
    below = injury.constrain(injury.InjuryStatus("returning", stage=injury.REJOIN_STAGE - 1))
    at = injury.constrain(injury.InjuryStatus("returning", stage=injury.REJOIN_STAGE))
    assert not below.allow_long and at.allow_long


def test_a_returning_session_is_capped_against_the_stage_not_the_history():
    constraint = injury.constrain(
        injury.InjuryStatus("returning", stage=0, pre_injury_weekly_min=300.0)
    )
    assert constraint.session_cap_min == pytest.approx(
        300.0 * injury.RETURN_STAGES[0] * C.RETURN_SESSION_SHARE
    )


# --- symptom-gated progression --------------------------------------------------


def test_a_tolerated_block_advances_and_a_flare_steps_back():
    tolerated = injury.InjuryStatus("returning", stage=2, pain_during=1.0, pain_next_day=1.0)
    assert injury.advance(tolerated).stage == 3
    flared = injury.InjuryStatus("returning", stage=2, pain_during=1.0, pain_next_day=6.0)
    assert injury.advance(flared).stage == 1


def test_next_day_pain_alone_is_enough_to_step_back():
    # The 48-hour rule: a session that felt fine can still have been too much.
    painless_during = injury.InjuryStatus(
        "returning", stage=3, pain_during=0.0, pain_next_day=8.0
    )
    assert injury.advance(painless_during).stage == 2


def test_completing_the_last_stage_ends_the_return():
    done = injury.InjuryStatus(
        "returning", stage=len(injury.RETURN_STAGES) - 1, pain_during=0.0, pain_next_day=0.0
    )
    assert injury.advance(done).state == "none"


def test_stepping_back_cannot_go_below_the_first_stage():
    assert injury.advance(injury.InjuryStatus("returning", stage=0, pain_next_day=9.0)).stage == 0


def test_advance_does_nothing_when_not_returning():
    for state in ("none", "niggle", "acute"):
        status = injury.InjuryStatus(state, pain_next_day=9.0)
        assert injury.advance(status) == status


# --- constraints reaching the schedule ------------------------------------------


def test_a_niggle_week_schedules_no_high_intensity():
    week = _week(_profile(), constraint=injury.constrain(injury.InjuryStatus("niggle")))
    assert all(D.zone_of(s.workout_type) != "z3" for s in week.sessions)
    assert "no_high_intensity" in week.warnings


def test_forbidden_intensity_folds_into_easy_not_into_threshold():
    # Moving a banned VO2 allocation into tempo would keep the minutes and call
    # it a restriction.
    policy = schedule.policy_for("peak", week_index=4, sport="running")
    limited = schedule.constrained_policy(
        policy, injury.constrain(injury.InjuryStatus("niggle"))
    )
    assert limited.distribution["z3"] == 0.0
    assert limited.distribution["z2"] == pytest.approx(policy.distribution["z2"])
    assert limited.distribution["z1"] > policy.distribution["z1"]


def test_an_acute_week_moves_to_the_offload_sport():
    week = _week(
        _profile(), constraint=injury.constrain(injury.InjuryStatus("acute", tissue="muscle"))
    )
    assert week.sessions
    assert all(s.sport == "cycling" for s in week.sessions)
    assert week.scheduled_min < 220.0


def test_a_bone_stress_week_schedules_nothing_and_says_why():
    week = _week(
        _profile(),
        constraint=injury.constrain(injury.InjuryStatus("acute", tissue="bone_stress")),
    )
    assert week.sessions == ()
    assert "no_training_scheduled" in week.warnings
    assert "screen_energy_availability" in week.warnings


def test_a_returning_week_is_smaller_than_a_healthy_one():
    healthy = _week(_profile())
    returning = _week(
        _profile(),
        constraint=injury.constrain(
            injury.InjuryStatus("returning", stage=0, pre_injury_weekly_min=220.0)
        ),
    )
    assert returning.scheduled_min < healthy.scheduled_min * 0.6
    assert all(D.zone_of(s.workout_type) == "z1" for s in returning.sessions)


def test_constraints_compose_with_every_philosophy():
    constraint = injury.constrain(injury.InjuryStatus("niggle"))
    for school in philosophy.catalogue():
        policy = schedule.policy_for("build", week_index=4, philosophy=school)
        week = schedule.build_week(
            _profile(), policy, 220.0, MONDAY, vdot=46.0, constraint=constraint
        )
        assert all(D.zone_of(s.workout_type) != "z3" for s in week.sessions), school.id


def test_bone_stress_stages_are_held_longer():
    assert injury.stage_weeks(injury.InjuryStatus("returning", tissue="bone_stress")) > (
        injury.stage_weeks(injury.InjuryStatus("returning", tissue="muscle"))
    )
