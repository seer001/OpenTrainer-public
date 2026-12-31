from __future__ import annotations

from opentrainer.analysis.planning import goal


def test_in_reach_when_goal_easier_than_current():
    f = goal.feasibility_time(42195.0, 13200, current_vdot=50.0, weeks=12)
    assert f.band == "in_reach"
    assert f.confidence >= 90
    assert f.predicted_now_s is not None and f.predicted_now_s < 13200


def test_unrealistic_big_gap_few_weeks():
    f = goal.feasibility_time(42195.0, 9900, current_vdot=45.0, weeks=4)
    assert f.band == "unrealistic"
    assert f.confidence < 35
    assert f.required > f.current


def test_reachable_stretch_with_enough_weeks():
    f = goal.feasibility_time(10000.0, 2400, current_vdot=50.0, weeks=24)
    assert f.band in ("realistic", "ambitious", "in_reach")
    assert 0 <= f.confidence <= 100


def test_power_goal():
    f = goal.feasibility_power(current_ftp=200.0, goal_ftp=230.0, weeks=12)
    assert f.metric == "power"
    assert f.required == 230.0 and f.current == 200.0
    assert 0 <= f.confidence <= 100
