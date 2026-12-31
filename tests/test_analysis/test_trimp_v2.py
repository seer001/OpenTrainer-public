"""TDD contract tests for stream-based TRIMP v2."""

from __future__ import annotations

import inspect
from datetime import date

import pandas as pd
import pytest

from opentrainer.analysis import constants as C
from opentrainer.analysis import metrics
from opentrainer.analysis.calculations.trimp import trimp_from_stream


def _constant_samples(duration_s: int, hr: float) -> list[tuple[float, float]]:
    return [(float(second), hr) for second in range(duration_s + 1)]


def test_metrics_trimp_has_single_formula_source() -> None:
    source = inspect.getsource(metrics.trimp)

    assert "average_hr_trimp(" in source
    assert "math.exp" not in source


def test_metrics_trimp_delegates_to_calculations_module() -> None:
    from opentrainer.analysis.calculations.trimp import average_hr_trimp

    for avg in (110.0, 140.0, 172.0):
        assert metrics.trimp(
            duration_s=1800,
            avg_hr=avg,
            rest_hr=45,
            max_hr=190,
            gender="male",
        ) == pytest.approx(average_hr_trimp(1800.0, avg, 45.0, 190.0, "male"))


def test_vectorized_and_scalar_average_hr_trimp_stay_in_lockstep() -> None:
    activity_date = date(2026, 7, 1)
    activities = pd.DataFrame(
        {
            "activity_id": [1],
            "local_date": [activity_date],
            "duration_s": [1800.0],
            "avg_hr": [172.0],
        }
    )
    rest_hr = pd.Series({activity_date: 45.0})

    out = metrics.trimp_per_activity(
        activities,
        rest_hr,
        max_hr=190.0,
        gender="male",
    )

    assert out.loc[0, "trimp"] == pytest.approx(
        metrics.trimp(1800.0, 172.0, 45.0, 190.0, "male"), rel=1e-9
    )


def test_constant_hr_stream_matches_average_hr_method() -> None:
    result = trimp_from_stream(
        _constant_samples(3600, 150.0),
        duration_s=3600.0,
        avg_hr=150.0,
        rest_hr=50.0,
        max_hr=190.0,
    )

    assert result.method == "stream"
    assert result.coverage == pytest.approx(1.0)
    assert result.version == C.TRIMP_ALGORITHM_VERSION
    assert result.value == pytest.approx(metrics.trimp(3600.0, 150.0, 50.0, 190.0), rel=1e-12)


def test_interval_stream_differs_from_average_hr_calculation() -> None:
    samples = [
        (float(second), 100.0 if second < 1800 else 180.0)
        for second in range(3601)
    ]
    result = trimp_from_stream(
        samples,
        duration_s=3600.0,
        avg_hr=140.0,
        rest_hr=50.0,
        max_hr=190.0,
    )
    expected = metrics.trimp(1800.0, 100.0, 50.0, 190.0) + metrics.trimp(
        1800.0, 180.0, 50.0, 190.0
    )

    assert result.method == "stream"
    assert result.coverage == pytest.approx(1.0)
    assert result.value == pytest.approx(expected, rel=1e-12)
    assert result.value != pytest.approx(metrics.trimp(3600.0, 140.0, 50.0, 190.0))


def test_long_gap_is_capped_for_both_coverage_and_contribution() -> None:
    samples = [(float(second), 150.0) for second in range(40)]
    samples.extend((float(second), 150.0) for second in range(60, 101))
    result = trimp_from_stream(
        samples,
        duration_s=100.0,
        avg_hr=150.0,
        rest_hr=50.0,
        max_hr=190.0,
    )

    assert result.method == "stream"
    assert result.coverage == pytest.approx(0.89)
    assert result.value == pytest.approx(metrics.trimp(89.0, 150.0, 50.0, 190.0), rel=1e-12)


def test_low_coverage_uses_average_hr_fallback() -> None:
    result = trimp_from_stream(
        [(0.0, 150.0), (100.0, 150.0)],
        duration_s=100.0,
        avg_hr=160.0,
        rest_hr=50.0,
        max_hr=190.0,
    )

    assert result.method == "average_hr_fallback"
    assert result.coverage == pytest.approx(0.1)
    assert result.value == pytest.approx(metrics.trimp(100.0, 160.0, 50.0, 190.0))


@pytest.mark.parametrize(
    ("rest_hr", "max_hr"),
    [(190.0, 190.0), (200.0, 190.0), (None, 190.0), (50.0, None)],
)
def test_bad_hr_bounds_return_invalid_result(rest_hr: float | None, max_hr: float | None) -> None:
    result = trimp_from_stream(
        [(0.0, 150.0), (1.0, 150.0)],
        duration_s=1.0,
        avg_hr=150.0,
        rest_hr=rest_hr,
        max_hr=max_hr,
    )

    assert result.value == 0.0
    assert result.method == "invalid_inputs"
    assert result.coverage == 0.0


def test_stream_provider_supports_running_and_cycling_without_db_access() -> None:
    activities = pd.DataFrame(
        {
            "activity_id": [1, 2],
            "local_date": [date(2026, 7, 1), date(2026, 7, 1)],
            "sport": ["running", "cycling"],
            "duration_s": [10.0, 10.0],
            "avg_hr": [150.0, 150.0],
        }
    )
    rest = pd.Series({date(2026, 7, 1): 50.0})
    samples = _constant_samples(10, 150.0)

    out = metrics.trimp_per_activity(
        activities,
        rest,
        max_hr=190.0,
        stream_provider=lambda activity_id: samples if activity_id in {1, 2} else None,
    )

    assert out["activity_id"].tolist() == [1, 2]
    assert out["trimp_method"].tolist() == ["stream", "stream"]
    assert out["coverage"].tolist() == pytest.approx([1.0, 1.0])
    assert out["trimp"].tolist() == pytest.approx([metrics.trimp(10.0, 150.0, 50.0, 190.0)] * 2)


def test_missing_stream_from_provider_falls_back_without_changing_value() -> None:
    activities = pd.DataFrame(
        {
            "activity_id": [1],
            "local_date": [date(2026, 7, 1)],
            "duration_s": [600.0],
            "avg_hr": [160.0],
        }
    )
    rest = pd.Series({date(2026, 7, 1): 50.0})
    out = metrics.trimp_per_activity(
        activities,
        rest,
        max_hr=190.0,
        stream_provider=lambda _activity_id: None,
    )

    assert out.loc[0, "trimp_method"] == "average_hr_fallback"
    assert out.loc[0, "coverage"] == 0.0
    assert out.loc[0, "trimp"] == pytest.approx(metrics.trimp(600.0, 160.0, 50.0, 190.0))
