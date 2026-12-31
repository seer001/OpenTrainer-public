"""TDD contract tests for the transparent Marathon Shape proxy v2."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from opentrainer.analysis import constants as C
from opentrainer.analysis import metrics

TODAY = date(2026, 6, 30)


def _runs(rows: list[tuple[int, int, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "activity_id": [activity_id for activity_id, weeks_ago, _ in rows],
            "local_date": [TODAY - timedelta(weeks=weeks_ago) for _, weeks_ago, _ in rows],
            "distance_m": [distance_km * 1000.0 for _, _, distance_km in rows],
        }
    )


def test_marathon_shape_uses_separate_mileage_and_long_run_windows() -> None:
    runs = _runs(
        [
            (1, 10, 40.0),  # outside both windows
            (2, 6, 8.0),   # mileage window only
            (3, 1, 30.0),  # both windows
        ]
    )
    result = metrics.marathon_shape(
        runs,
        TODAY,
        mileage_window_weeks=8,
        long_run_window_weeks=2,
    )

    assert result.weekly_mileage_km == pytest.approx((8.0 + 30.0) / 8)
    assert result.long_run_count == 1
    assert result.long_run_completion == pytest.approx(30.0 / (42.195 * 0.75))
    assert result.target_distance_km == pytest.approx(42.195)
    assert result.mileage_window_weeks == 8
    assert result.long_run_window_weeks == 2


def test_marathon_shape_long_run_component_averages_multiple_runs() -> None:
    distances = [24.0, 28.0, 30.0]
    runs = _runs([(i + 1, i + 1, distance) for i, distance in enumerate(distances)])
    result = metrics.marathon_shape(runs, TODAY, long_run_window_weeks=4)
    target_long_run = 42.195 * 0.75
    expected_completion = sum(min(d / target_long_run, 1.0) for d in distances) / len(distances)

    assert result.long_run_count == 3
    assert result.long_run_completion == pytest.approx(expected_completion)
    assert result.long_run_component == pytest.approx(
        metrics.basic_endurance(42.195) * expected_completion
    )


def test_marathon_shape_weight_controls_components_and_is_bounded() -> None:
    runs = _runs([(1, 1, 30.0), (2, 2, 10.0)])
    mileage_only = metrics.marathon_shape(runs, TODAY, mileage_weight=1.0)
    long_only = metrics.marathon_shape(runs, TODAY, mileage_weight=0.0)
    assert mileage_only.shape_pct == pytest.approx(mileage_only.mileage_component)
    assert long_only.shape_pct == pytest.approx(long_only.long_run_component)
    assert mileage_only.mileage_weight == 1.0
    with pytest.raises(ValueError):
        metrics.marathon_shape(runs, TODAY, mileage_weight=1.1)
    with pytest.raises(ValueError):
        metrics.marathon_shape(runs, TODAY, mileage_window_weeks=3, long_run_window_weeks=4)


def test_marathon_shape_empty_and_stale_are_explainable() -> None:
    empty = metrics.marathon_shape(pd.DataFrame(), TODAY)
    assert empty.shape_pct == 0.0
    assert empty.reason == "no_eligible_activities"
    assert empty.freshness == "unknown"

    stale = metrics.marathon_shape(
        _runs([(1, 10, 30.0)]),
        TODAY,
        mileage_window_weeks=4,
        long_run_window_weeks=2,
    )
    assert stale.shape_pct == 0.0
    assert stale.reason == "stale_window"
    assert stale.freshness == "stale"


def test_marathon_shape_supports_different_target_distances() -> None:
    runs = _runs([(1, 1, 10.0)])
    ten_k = metrics.marathon_shape(runs, TODAY, target_distance_km=10.0)
    marathon = metrics.marathon_shape(runs, TODAY, target_distance_km=42.195)
    assert ten_k.target_distance_km == 10.0
    assert ten_k.long_run_count == 1
    assert ten_k.long_run_completion == pytest.approx(1.0)
    assert marathon.target_distance_km == 42.195
    assert marathon.long_run_count == 0


def test_marathon_shape_defaults_match_contract_constants() -> None:
    result = metrics.marathon_shape(_runs([(1, 1, 30.0)]), TODAY)
    assert result.mileage_window_weeks == C.MARATHON_SHAPE_WEEKS
    assert result.long_run_window_weeks == C.MARATHON_LONG_RUN_WEEKS
    assert result.mileage_weight == C.MARATHON_MILEAGE_WEIGHT
