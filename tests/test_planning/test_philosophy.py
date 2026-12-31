"""Training philosophies and the evidence registry behind them.

The registry's job is to make an unsourced number visible, so most of these
tests are integrity checks on the citations themselves. The scheduling tests
then prove the philosophies are real: choosing one has to change the week.
"""
from __future__ import annotations

from datetime import date

import pytest

from opentrainer.analysis.planning import distribution as D
from opentrainer.analysis.planning import evidence, library, philosophy, schedule
from opentrainer.analysis.planning.profile import AthleteProfile, DayCapacity

MONDAY = date(2026, 8, 31)
ATHLETE = AthleteProfile(
    days=tuple(
        DayCapacity(weekday=weekday, capacity_min=minutes, frequency=1.0)
        for weekday, minutes in ((1, 45.0), (2, 55.0), (3, 45.0), (4, 60.0), (5, 45.0), (6, 45.0))
    ),
    long_day=4,
    baseline_weekly_min=150.0,
    ceiling_weekly_min=295.0,
    session_floor_min=40.0,
    source="user",
    observed_weeks=12,
)


# --- evidence registry integrity ------------------------------------------------


def test_every_entry_states_its_own_limitation():
    for item in evidence.BY_ID.values():
        assert item.caveat.strip(), f"{item.id} has no caveat"
        assert item.claim.strip() and item.citation.strip() and item.url.startswith("http")


def test_designs_and_strengths_are_from_the_controlled_vocabulary():
    for item in evidence.BY_ID.values():
        assert item.design in evidence.DESIGNS
        assert item.strength in evidence.STRENGTHS


def test_unknown_evidence_id_raises_rather_than_returning_nothing():
    # A parameter must not be able to cite a source that is not in the registry.
    with pytest.raises(KeyError):
        evidence.get("made_up_2099")


def test_strongest_reports_the_best_design_grade_present():
    assert evidence.strongest(("rosenblat_2025_tid_nma", "villarroel_2025_hybrid")) == "strong"
    assert evidence.strongest(("villarroel_2025_hybrid",)) == "emerging"
    assert evidence.strongest(()) == "none"


# --- philosophy integrity -------------------------------------------------------


def test_every_philosophy_cites_only_registered_evidence():
    for school in philosophy.catalogue():
        assert school.evidence_ids, f"{school.id} cites nothing"
        assert len(school.evidence) == len(school.evidence_ids)


def test_every_philosophy_covers_every_phase_and_sums_to_one():
    for school in philosophy.catalogue():
        for phase in philosophy.PHASES:
            intent = school.phases[phase]
            total = sum(intent.distribution.values())
            assert total == pytest.approx(1.0), f"{school.id}/{phase} sums to {total}"


def test_every_philosophy_names_its_tradeoff():
    # A menu that only lists upsides is marketing, not a choice.
    for school in philosophy.catalogue():
        assert school.tradeoff.strip(), f"{school.id} claims no downside"
        assert school.rationale.strip()


def test_weakly_evidenced_philosophies_say_so_in_their_tradeoff():
    for school in philosophy.catalogue():
        if school.evidence_strength in ("limited", "emerging"):
            assert "證據" in school.tradeoff, f"{school.id} hides its evidence quality"


def test_the_default_is_the_sequenced_philosophy():
    assert philosophy.default().id == philosophy.DEFAULT_ID
    assert philosophy.default().evidence_strength == "strong"


def test_distribution_shapes_match_their_names():
    # Pyramidal means z2 > z3; polarized means z3 > z2. A philosophy whose numbers
    # contradict its own name would mislead every athlete who picks it.
    pyramidal = philosophy.get("pyramidal")
    for phase in philosophy.PHASES:
        dist = pyramidal.phases[phase].distribution
        assert dist["z2"] > dist["z3"], f"pyramidal/{phase} is not pyramidal"
    polarized = philosophy.get("polarized")
    for phase in ("build", "peak", "taper"):
        dist = polarized.phases[phase].distribution
        assert dist["z3"] > dist["z2"], f"polarized/{phase} is not polarized"


def test_the_sequenced_philosophy_actually_moves_from_pyramidal_to_polarized():
    school = philosophy.get("pyramidal_to_polarized")
    base, peak = school.phases["base"].distribution, school.phases["peak"].distribution
    assert base["z2"] > base["z3"]
    assert peak["z3"] > peak["z2"]


def test_taper_cuts_volume_inside_the_evidenced_band():
    # The taper meta-analysis supports a 41-60% volume reduction with intensity
    # and frequency held. A table outside that band would not be what it cites.
    for school in philosophy.catalogue():
        final = school.taper.volume_scale[-1]
        assert 0.40 <= final <= 0.59, f"{school.id} race week at {final}"
        assert school.taper.hold_intensity and school.taper.hold_frequency


def test_deload_policies_can_be_triggered_by_state_not_only_by_calendar():
    # The deload RCT is evidence against deloading on a calendar regardless of
    # state, so no philosophy may be purely scheduled.
    for school in philosophy.catalogue():
        assert school.deload.mode in ("reactive", "hybrid"), school.id


# --- sport translation ----------------------------------------------------------


@pytest.mark.parametrize("sport", ["running", "trail_running", "cycling"])
def test_sport_translation_never_changes_a_workout_s_zone(sport: str):
    # The distribution contract is built on zone membership. A translation that
    # moved a z2 type into z3 would break it invisibly.
    for school in philosophy.catalogue():
        for phase in philosophy.PHASES:
            intent = school.phases[phase]
            assert D.zone_of(schedule.sport_type(intent.z2_type, sport)) == "z2"
            assert D.zone_of(schedule.sport_type(intent.z3_type, sport)) == "z3"


@pytest.mark.parametrize("sport", ["running", "trail_running", "cycling"])
def test_every_translated_type_is_prescribable_by_the_library(sport: str):
    for school in philosophy.catalogue():
        for phase in philosophy.PHASES:
            for raw in (school.phases[phase].z2_type, school.phases[phase].z3_type):
                workout = schedule.sport_type(raw, sport)
                prescription = library.prescribe(
                    workout, vdot=50.0, target_duration_s=2400, sport=sport, ftp=220.0
                )
                assert prescription["structure"], f"{sport}/{workout} has no structure"
                assert prescription.get("warmup_min", 0) > 0, f"{sport}/{workout} has no warm-up"


# --- philosophies actually change the plan --------------------------------------


def _week(school: philosophy.Philosophy, phase: str = "build", week_index: int = 4):
    policy = schedule.policy_for(phase, week_index=week_index, sport="running", philosophy=school)
    return schedule.build_week(ATHLETE, policy, 150.0, MONDAY, vdot=50.0)


def test_choosing_a_philosophy_changes_the_week():
    shapes = {
        school.id: tuple(
            (s.workout_type, round(s.target_duration_s / 60)) for s in _week(school).sessions
        )
        for school in philosophy.catalogue()
    }
    assert len(set(shapes.values())) >= 5, f"philosophies collapse to the same week: {shapes}"


def test_every_philosophy_still_meets_its_own_distribution():
    for school in philosophy.catalogue():
        for phase in philosophy.PHASES:
            week = _week(school, phase)
            assert week.check.within_tolerance, (
                f"{school.id}/{phase}: {week.check.actual} vs {week.check.target}"
            )


def test_polarized_schedules_more_hard_time_than_pyramidal():
    polarized = _week(philosophy.get("polarized")).check.actual
    pyramidal = _week(philosophy.get("pyramidal")).check.actual
    assert polarized["z3"] > pyramidal["z3"]
    assert pyramidal["z2"] > polarized["z2"]


def test_sweetspot_puts_the_most_time_in_the_middle_zone():
    middles = {
        school.id: _week(school).check.actual["z2"] for school in philosophy.catalogue()
    }
    assert max(middles, key=lambda k: middles[k]) == "sweetspot_compressed"


def test_the_week_records_which_philosophy_built_it():
    policy = schedule.policy_for("build", week_index=0, philosophy=philosophy.get("polarized"))
    assert policy.philosophy_id == "polarized"


def test_a_deload_can_be_forced_by_state_before_its_scheduled_week():
    normal = schedule.policy_for("build", week_index=0)
    forced = schedule.policy_for("build", week_index=0, force_deload=True)
    assert normal.week_kind == "normal"
    assert forced.week_kind == "deload" and forced.quality_slots == 0


def test_each_philosophy_uses_its_own_deload_cadence():
    # Sweet spot deloads every third week because it lives closer to threshold.
    sweetspot = philosophy.get("sweetspot_compressed")
    assert sweetspot.deload.every_n_weeks == 3
    policy = schedule.policy_for("build", week_index=2, philosophy=sweetspot)
    assert policy.week_kind == "deload"
    standard = schedule.policy_for("build", week_index=2, philosophy=philosophy.default())
    assert standard.week_kind == "normal"


# --- recommendation -------------------------------------------------------------


def test_recommend_returns_the_whole_catalogue_and_never_hides_an_option():
    # Rosenblat found no significant ranking between models. Ranking is the most
    # this may do; removing a choice would claim more than the evidence supports.
    ranked = philosophy.recommend(
        weekly_hours=3.0, sessions_per_week=5, sport="running", calibre="recreational"
    )
    assert len(ranked) == len(philosophy.catalogue())
    assert [r.score for r in ranked] == sorted((r.score for r in ranked), reverse=True)


def test_a_time_crunched_athlete_is_pointed_at_the_compressed_philosophy():
    ranked = philosophy.recommend(
        weekly_hours=3.0, sessions_per_week=5, sport="running", calibre="recreational"
    )
    assert ranked[0].philosophy.id == "sweetspot_compressed"


def test_a_high_volume_competitive_athlete_is_not():
    ranked = philosophy.recommend(
        weekly_hours=10.0, sessions_per_week=7, sport="running", calibre="competitive"
    )
    ids = [r.philosophy.id for r in ranked]
    assert ids.index("polarized") < ids.index("sweetspot_compressed")


def test_a_trail_athlete_is_pointed_at_the_mountain_philosophy():
    ranked = philosophy.recommend(
        weekly_hours=6.0, sessions_per_week=5, sport="trail_running", calibre="recreational"
    )
    assert ranked[0].philosophy.id == "mountain_vertical"


def test_unsuitable_choices_carry_a_reason_rather_than_disappearing():
    ranked = philosophy.recommend(
        weekly_hours=2.0, sessions_per_week=3, sport="running", calibre="recreational"
    )
    norwegian = next(r for r in ranked if r.philosophy.id == "threshold_norwegian")
    assert norwegian.warnings, "an unsuitable philosophy must say why"
    assert any("6" in w for w in norwegian.warnings)
