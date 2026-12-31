from __future__ import annotations

import pytest

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import demand


def test_resolves_known_event():
    p = demand.demand_profile("road_run", "marathon")
    assert p["aerobic_endurance"] == pytest.approx(0.45)
    assert sum(p.values()) == pytest.approx(1.0)


def test_unknown_event_falls_back_to_discipline_default():
    p = demand.demand_profile("cycling", "gravel_epic")  # not in table
    assert p == C.DEMAND_PROFILES[("cycling", "_default")]


def test_unknown_discipline_raises():
    with pytest.raises(ValueError):
        demand.demand_profile("swimming", "10k")


def test_dominant_ability_helper():
    assert demand.dominant_ability("road_run", "5k") == "vo2max"
    assert demand.dominant_ability("cycling", "long") == "aerobic_endurance"
