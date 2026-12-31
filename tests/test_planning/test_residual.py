from __future__ import annotations

import pytest

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import residual


def test_full_at_day_zero():
    assert residual.residual_remaining("aerobic_endurance", 0) == pytest.approx(1.0)


def test_monotone_decay():
    a = residual.residual_remaining("vo2max", 5)
    b = residual.residual_remaining("vo2max", 15)
    assert 1.0 > a > b > 0.0


def test_decayed_at_one_residual_window():
    # exp(-tau/tau) = 1/e ≈ 0.368
    val = residual.residual_remaining("neuromuscular", C.RESIDUAL_DAYS["neuromuscular"])
    assert val == pytest.approx(0.3679, abs=0.01)


def test_unknown_ability_raises():
    with pytest.raises(KeyError):
        residual.residual_remaining("magic", 1)


def test_sequence_order_shortest_residual_last():
    order = residual.realization_order(["aerobic_endurance", "vo2max", "neuromuscular"])
    # furthest-from-race (longest residual) first, nearest-race (shortest) last
    assert order[0] == "aerobic_endurance"
    assert order[-1] == "neuromuscular"
