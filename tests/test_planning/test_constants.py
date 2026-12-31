from __future__ import annotations

import pytest

from opentrainer.analysis import constants as C


def test_demand_profiles_sum_to_one():
    for key, profile in C.DEMAND_PROFILES.items():
        assert set(profile) == set(C.ABILITIES), f"{key} missing abilities"
        assert sum(profile.values()) == pytest.approx(1.0, abs=1e-6), key


def test_every_discipline_has_default():
    disciplines = {disc for (disc, _ev) in C.DEMAND_PROFILES}
    for disc in disciplines:
        assert (disc, "_default") in C.DEMAND_PROFILES


def test_residual_days_cover_abilities():
    for ability in C.ABILITIES:
        assert C.RESIDUAL_DAYS[ability] > 0


def test_guardrail_constants_present():
    assert C.CTL_RAMP_CAP_PCT > 0
    assert C.TSB_FLOOR < 0
    assert 0 < C.READINESS_SWC_K <= 1
    assert C.READINESS_BASELINE_DAYS >= 7
    assert C.TAPER_TSB_RANGE[0] < C.TAPER_TSB_RANGE[1]
