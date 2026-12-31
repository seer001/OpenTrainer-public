from __future__ import annotations

import math

import pytest

from opentrainer.analysis.planning import library


def test_pace_comes_from_vdot():
    p = library.prescribe("tempo", vdot=53.0, target_duration_s=1200)
    from opentrainer.analysis import metrics
    assert p["pace_s_per_km"] == pytest.approx(metrics.daniels_paces(53.0)["T"])
    assert p["type"] == "tempo"


def test_cruise_is_5to1_intervals():
    p = library.prescribe("cruise", vdot=53.0, target_duration_s=1800)
    assert p["reps"] >= 3
    assert "5:1" in p["structure"] or "5 min" in p["structure"]


def test_vo2_uses_I_pace_and_min_reps():
    p = library.prescribe("vo2", vdot=53.0, target_duration_s=1500)
    from opentrainer.analysis import metrics
    assert p["pace_s_per_km"] == pytest.approx(metrics.daniels_paces(53.0)["I"])
    assert p["reps"] >= 4


def test_rest_has_nan_pace_and_zero_load():
    p = library.prescribe("rest", vdot=53.0, target_duration_s=0)
    assert math.isnan(p["pace_s_per_km"])
    assert p["target_load"] == 0.0


def test_load_monotonic_in_duration():
    a = library.prescribe("tempo", 53.0, 1200)["target_load"]
    b = library.prescribe("tempo", 53.0, 2400)["target_load"]
    assert b > a > 0


def test_types_by_ability_mapping_present():
    assert "threshold" in library.WORKOUT_TYPES_BY_ABILITY
    assert "tempo" in library.WORKOUT_TYPES_BY_ABILITY["threshold"]
