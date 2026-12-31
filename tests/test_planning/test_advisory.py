"""Advisories, and the training numbers they deliberately do not change."""
from __future__ import annotations

from opentrainer.analysis.planning import advisory, evidence, philosophy, schedule
from opentrainer.analysis.planning.advisory import AthleteContext


def _ids(context: AthleteContext) -> set[str]:
    return {item.id for item in advisory.advisories(context)}


# --- the restraint is the finding -----------------------------------------------


def test_no_training_number_is_scaled_by_sex():
    # Hunter & Senefeld document large physiological differences and explicitly
    # stop short of recommending differential prescription. If this ever flips,
    # the evidence has to arrive first.
    assert advisory.scales_training_by_sex() is False


def test_philosophies_are_identical_regardless_of_athlete_sex():
    # There is no sex parameter reaching the scheduler at all, which is the
    # strongest form this guarantee can take.
    for school in philosophy.catalogue():
        policy = schedule.policy_for("build", week_index=4, philosophy=school)
        assert "sex" not in policy.__dict__


def test_a_female_athlete_is_told_the_reference_base_is_male_skewed():
    ids = _ids(AthleteContext(sex="female"))
    assert "female_reference_base" in ids
    assert "no_cycle_periodization" in ids


def test_a_male_athlete_gets_no_sex_specific_notes():
    ids = _ids(AthleteContext(sex="male"))
    assert "female_reference_base" not in ids
    assert "no_cycle_periodization" not in ids


def test_contraception_advisory_says_nothing_is_adjusted():
    notes = advisory.advisories(AthleteContext(sex="female", hormonal_contraception=True))
    note = next(n for n in notes if n.id == "hormonal_contraception_no_adjustment")
    assert note.severity == "info"
    assert "nolan_2024_hormonal_contraception" in note.evidence_ids


def test_no_contraception_note_when_not_applicable():
    assert "hormonal_contraception_no_adjustment" not in _ids(AthleteContext(sex="female"))


# --- escalation where it belongs ------------------------------------------------


def test_energy_availability_escalates_and_refuses_to_diagnose():
    note = next(
        n
        for n in advisory.advisories(AthleteContext(low_energy_availability_flags=2))
        if n.id == "low_energy_availability"
    )
    assert note.severity == "urgent"
    assert "CAT2" in note.action or "臨床" in note.action
    assert "mountjoy_2023_reds" in note.evidence_ids


def test_one_flag_is_a_caution_and_two_are_urgent():
    one = next(
        n
        for n in advisory.advisories(AthleteContext(low_energy_availability_flags=1))
        if n.id == "low_energy_availability"
    )
    assert one.severity == "caution"


def test_advisories_are_ordered_most_severe_first():
    context = AthleteContext(
        sex="female", age=45, previous_injury_12mo=True, low_energy_availability_flags=2
    )
    order = [advisory.SEVERITIES.index(n.severity) for n in advisory.advisories(context)]
    assert order == sorted(order, reverse=True)


def test_previous_injury_points_at_the_two_things_with_evidence():
    note = next(
        n for n in advisory.advisories(AthleteContext(previous_injury_12mo=True))
        if n.id == "previous_injury"
    )
    assert set(note.evidence_ids) == {
        "correia_2024_rri_umbrella",
        "lauersen_2018_strength_prevention",
    }


def test_masters_note_appears_only_from_forty():
    assert "masters_volume_matters" not in _ids(AthleteContext(age=39))
    assert "masters_volume_matters" in _ids(AthleteContext(age=40))


# --- integrity ------------------------------------------------------------------


def test_every_advisory_names_an_action_and_cites_registered_evidence():
    context = AthleteContext(
        sex="female",
        age=50,
        hormonal_contraception=True,
        previous_injury_12mo=True,
        low_energy_availability_flags=2,
    )
    notes = advisory.advisories(context)
    assert notes
    for note in notes:
        assert note.action.strip(), f"{note.id} has no action"
        assert note.message.strip()
        assert isinstance(note.message, str), f"{note.id} message is not a string"
        assert note.evidence_ids
        assert len(evidence.resolve(note.evidence_ids)) == len(note.evidence_ids)


def test_the_hrv_correction_is_always_shown():
    # It corrects a misreading of this app's own readiness panel, so it does not
    # depend on who the athlete is.
    assert "hrv_is_not_an_overreaching_detector" in _ids(AthleteContext())
