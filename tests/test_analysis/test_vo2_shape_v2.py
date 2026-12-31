"""TDD contract tests for the v2 effective VO2max shape calculation."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from opentrainer.analysis import constants as C
from opentrainer.analysis import metrics


def _rest(*days: str) -> pd.Series:
    return pd.Series(
        {date.fromisoformat(day): 50.0 for day in days},
        dtype="float64",
    )


def _runs() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "activity_id": 1,
                "local_date": date(2026, 6, 1),
                "sport": "running",
                "distance_m": 10_000.0,
                "duration_s": 2_700.0,
                "avg_hr": 160.0,
                "include_in_vo2max": 1,
            },
            {
                "activity_id": 2,
                "local_date": date(2026, 6, 2),
                "sport": "running",
                "distance_m": 12_000.0,
                "duration_s": 3_600.0,
                "avg_hr": 170.0,
                "include_in_vo2max": 1,
            },
            {
                "activity_id": 3,
                "local_date": date(2026, 6, 3),
                "sport": "running",
                "distance_m": 10_000.0,
                "duration_s": 2_700.0,
                "avg_hr": 160.0,
                "include_in_vo2max": 0,
            },
            {
                "activity_id": 4,
                "local_date": date(2026, 5, 1),
                "sport": "running",
                "distance_m": 10_000.0,
                "duration_s": 2_700.0,
                "avg_hr": 160.0,
                "include_in_vo2max": 1,
            },
            {
                "activity_id": 5,
                "local_date": date(2026, 6, 4),
                "sport": "trail_running",
                "distance_m": 8_000.0,
                "duration_s": 3_600.0,
                "avg_hr": 160.0,
                "include_in_vo2max": 1,
                "grade_adjusted_pace_s_per_km": None,
            },
        ]
    )


def test_vo2_shape_uses_30_day_arithmetic_mean_and_metadata() -> None:
    runs = _runs()
    result = metrics.effective_vo2max_shape(
        runs,
        max_hr=190.0,
        rest_hr_by_date=_rest("2026-05-01", "2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04"),
        as_of=date(2026, 6, 4),
        gap_col="grade_adjusted_pace_s_per_km",
    )

    expected = metrics.effective_vo2max(
        runs.iloc[[0, 1]],
        max_hr=190.0,
        rest_hr_by_date=_rest("2026-06-01", "2026-06-02"),
        gap_col="grade_adjusted_pace_s_per_km",
    )
    assert result.shape == pytest.approx(expected["vo2max"].mean())
    assert result.estimate == pytest.approx(expected.iloc[-1]["vo2max"])
    assert result.sample_count == 2
    assert result.range_start == date(2026, 6, 1)
    assert result.range_end == date(2026, 6, 2)
    assert result.date_range == (date(2026, 6, 1), date(2026, 6, 2))
    assert result.correction_factor == 1.0
    assert result.freshness == "current"
    assert result.algorithm_version == C.VO2_SHAPE_ALGORITHM_VERSION


def test_vo2_shape_applies_correction_factor_after_mean() -> None:
    result = metrics.effective_vo2max_shape(
        _runs().iloc[[0, 1]],
        max_hr=190.0,
        rest_hr_by_date=_rest("2026-06-01", "2026-06-02"),
        as_of=date(2026, 6, 4),
        correction_factor=1.1,
    )
    baseline = metrics.effective_vo2max_shape(
        _runs().iloc[[0, 1]],
        max_hr=190.0,
        rest_hr_by_date=_rest("2026-06-01", "2026-06-02"),
        as_of=date(2026, 6, 4),
    )
    assert result.shape == pytest.approx(baseline.shape * 1.1)
    assert result.estimate == pytest.approx(baseline.estimate * 1.1)
    assert result.correction_factor == 1.1


def test_vo2_shape_excludes_annotation_flag_and_trail_without_gap() -> None:
    runs = _runs()
    result = metrics.effective_vo2max_shape(
        runs,
        max_hr=190.0,
        rest_hr_by_date=_rest(
            "2026-05-01", "2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04"
        ),
        as_of=date(2026, 6, 4),
        gap_col="grade_adjusted_pace_s_per_km",
    )
    assert result.sample_count == 2
    assert result.excluded_activity_ids == (3, 5)


def test_vo2_shape_accepts_trail_with_positive_gap() -> None:
    runs = _runs().copy()
    runs.loc[runs["activity_id"] == 5, "grade_adjusted_pace_s_per_km"] = 270.0
    result = metrics.effective_vo2max_shape(
        runs,
        max_hr=190.0,
        rest_hr_by_date=_rest(
            "2026-05-01", "2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04"
        ),
        as_of=date(2026, 6, 4),
        gap_col="grade_adjusted_pace_s_per_km",
    )
    assert result.sample_count == 3
    assert result.excluded_activity_ids == (3,)


def test_vo2_shape_expired_window_is_stale_and_unknown_value() -> None:
    result = metrics.effective_vo2max_shape(
        _runs().iloc[[0]],
        max_hr=190.0,
        rest_hr_by_date=_rest("2026-06-01"),
        as_of=date(2026, 7, 15),
    )
    assert result.shape is None
    assert result.estimate is None
    assert result.sample_count == 0
    assert result.range_start is None
    assert result.range_end is None
    assert result.freshness == "stale"
    assert result.reason == "expired_window"
    assert result.freshness_days == 44


def test_vo2_shape_empty_input_is_unknown_not_fake_zero() -> None:
    result = metrics.effective_vo2max_shape(
        pd.DataFrame(),
        max_hr=190.0,
        rest_hr_by_date=pd.Series(dtype="float64"),
        as_of=date(2026, 7, 15),
    )
    assert result.shape is None
    assert result.estimate is None
    assert result.sample_count == 0
    assert result.freshness == "unknown"
    assert result.reason == "no_eligible_activities"
