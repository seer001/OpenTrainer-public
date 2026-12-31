"""TDD contract tests for default monotony/strain v2 and load provenance."""

from __future__ import annotations

import pandas as pd
import pytest

from opentrainer.analysis import metrics


def _daily(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2026-07-01", periods=len(values), freq="D"))


def test_monotony_cap_is_on_v2_scale() -> None:
    from opentrainer.analysis import constants as C

    # v2 monotony is bounded to [0, 1], so its cap must be triggerable.
    assert 0.0 < C.MONOTONY_CAP < 1.0
    # Foster-scale 2.0 maps to m / (1 + m) = 2 / 3 on the v2 scale.
    assert pytest.approx(2.0 / 3.0, abs=0.01) == C.MONOTONY_CAP


def test_default_monotony_uses_v2_formula_and_strain_scale() -> None:
    out = metrics.monotony_strain(_daily([100.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]))

    assert out.iloc[-1]["monotony"] == pytest.approx(0.2898979486, rel=1e-9)
    assert out.iloc[-1]["weekly_load"] == pytest.approx(100.0)
    assert out.iloc[-1]["strain"] == pytest.approx(57.97958971, rel=1e-9)


def test_v2_monotony_all_zero_week_is_zero_not_infinite() -> None:
    out = metrics.monotony_strain(_daily([0.0] * 7))

    assert out.iloc[-1].to_dict() == {
        "monotony": 0.0,
        "weekly_load": 0.0,
        "strain": 0.0,
    }


def test_v2_monotony_single_spike_is_bounded() -> None:
    out = metrics.monotony_strain(_daily([0.0, 0.0, 0.0, 100.0, 0.0, 0.0, 0.0]))

    assert 0.0 < out.iloc[-1]["monotony"] < 1.0
    assert out.iloc[-1]["strain"] == pytest.approx(57.97958971, rel=1e-9)


def test_legacy_helper_remains_available_for_comparison_only() -> None:
    legacy = metrics.legacy_monotony_strain(_daily([50.0] * 7))
    current = metrics.monotony_strain(_daily([50.0] * 7))

    assert legacy.iloc[-1]["monotony"] > 1000.0
    assert current.iloc[-1]["monotony"] == pytest.approx(1.0)


def test_training_load_exposes_raw_and_all_time_max_percentages() -> None:
    out = metrics.training_load_series(
        _daily([100.0, 0.0]),
        all_time_max_ctl=200.0,
        all_time_max_atl=400.0,
    )

    assert out.iloc[0]["ctl"] == pytest.approx(100.0)
    assert out.iloc[0]["atl"] == pytest.approx(100.0)
    assert out.iloc[0]["ctl_pct_all_time_max"] == pytest.approx(50.0)
    assert out.iloc[0]["atl_pct_all_time_max"] == pytest.approx(25.0)
    assert out.iloc[-1]["ctl_pct_all_time_max"] < out.iloc[0]["ctl_pct_all_time_max"]
