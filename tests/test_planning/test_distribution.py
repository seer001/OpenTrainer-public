"""Intensity distribution is a measurement and an acceptance condition (ADR-0012 §2)."""
from __future__ import annotations

from dataclasses import dataclass

import pytest

from opentrainer.analysis.planning import distribution as D


@dataclass(frozen=True)
class _Session:
    workout_type: str
    target_duration_s: float
    prescription: dict


def _s(workout_type: str, minutes: float, **prescription: float) -> _Session:
    return _Session(workout_type, minutes * 60.0, dict(prescription))


def test_rest_occupies_no_zone():
    assert D.zone_of("rest") is None
    assert D.zone_minutes("rest", 3600) == {"z1": 0.0, "z2": 0.0, "z3": 0.0}


def test_unknown_type_is_treated_as_easy():
    # An unknown type must not silently inflate the hard-time budget.
    assert D.zone_of("stroll") == "z1"


def test_warmup_and_cooldown_are_z1():
    # The whole point: a 54-min VO2 session is not 54 min of z3. Charging the
    # full session to its hardest zone is how a plan doubles its own hard target.
    minutes = D.zone_minutes("vo2", 54 * 60, warmup_min=15, cooldown_min=10)
    assert minutes["z3"] == pytest.approx(29.0)
    assert minutes["z1"] == pytest.approx(25.0)


def test_bookends_cannot_exceed_the_session():
    minutes = D.zone_minutes("vo2", 20 * 60, warmup_min=15, cooldown_min=10)
    assert minutes["z1"] == pytest.approx(20.0)
    assert minutes["z3"] == pytest.approx(0.0)


def test_easy_session_is_all_z1_even_with_bookends_recorded():
    minutes = D.zone_minutes("easy", 40 * 60, warmup_min=10, cooldown_min=5)
    assert minutes["z1"] == pytest.approx(40.0)


def test_shares_sum_to_one():
    sessions = [_s("easy", 45), _s("tempo", 40, warmup_min=12, cooldown_min=8), _s("long", 80)]
    assert sum(D.shares(sessions).values()) == pytest.approx(1.0)


def test_empty_week_is_reported_out_of_tolerance():
    # Scheduling nothing must not be a way to satisfy an intensity target.
    check = D.verify([], {"z1": 0.8, "z2": 0.15, "z3": 0.05}, tolerance=0.05)
    assert not check.within_tolerance
    assert check.worst_zone is None


def test_deviation_exactly_at_tolerance_passes():
    # 85/15/0 against 80/15/5 deviates by exactly the tolerance in z1 and z3.
    # Ratios of summed floats land a few ulps either side; the contract is
    # inclusive, so this must not fail on rounding noise.
    sessions = [_s("easy", 85), _s("tempo", 15, warmup_min=0, cooldown_min=0)]
    check = D.verify(sessions, {"z1": 0.80, "z2": 0.15, "z3": 0.05}, tolerance=0.05)
    assert check.within_tolerance


def test_a_week_that_misses_names_the_worst_zone():
    # The old peak week: 44% hard against a 15% target.
    sessions = [_s("vo2", 44, warmup_min=0, cooldown_min=0), _s("easy", 56)]
    check = D.verify(sessions, {"z1": 0.80, "z2": 0.05, "z3": 0.15}, tolerance=0.05)
    assert not check.within_tolerance
    assert check.worst_zone == "z3"
    assert check.deviation["z3"] == pytest.approx(0.29)
