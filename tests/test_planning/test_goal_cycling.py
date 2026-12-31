"""Event-aware cycling goals: power-to-weight (climb) + distance completion (gran fondo)."""
from __future__ import annotations

from opentrainer.analysis.planning import goal


def test_event_meta_is_sport_specific():
    assert goal.event_meta("road_run", "10k")["goal_kind"] == "time"
    assert goal.event_meta("cycling", "ftp")["goal_kind"] == "power"
    assert goal.event_meta("cycling", "climb")["goal_kind"] == "wkg"
    assert goal.event_meta("cycling", "long")["goal_kind"] == "distance"
    # human-readable labels, not raw keys
    assert goal.event_meta("cycling", "climb")["label"] != "climb"


def test_wkg_uses_power_to_weight():
    f = goal.feasibility_wkg(current_ftp=200.0, weight_kg=70.0, goal_wkg=3.5, weeks=16)
    assert f.metric == "wkg"
    assert abs(f.current - 200.0 / 70.0) < 1e-6
    assert f.required == 3.5
    assert 0 <= f.confidence <= 100


def test_wkg_in_reach_when_already_strong():
    f = goal.feasibility_wkg(current_ftp=300.0, weight_kg=70.0, goal_wkg=3.5, weeks=8)
    assert f.band == "in_reach"  # 4.28 W/kg already above 3.5


def test_endurance_distance_completion():
    f = goal.feasibility_endurance(current_km=80.0, goal_km=160.0, weeks=16)
    assert f.metric == "distance"
    assert f.required == 160.0 and f.current == 80.0
    assert 0 <= f.confidence <= 100


def test_endurance_in_reach_when_already_covering_distance():
    f = goal.feasibility_endurance(current_km=200.0, goal_km=160.0, weeks=12)
    assert f.band == "in_reach"
