"""Regression and performance tests for the stream-window search."""

from __future__ import annotations

import random
import time
from collections.abc import Callable

import pytest

from opentrainer.api.services.analysis import (
    _best_stream_window,
    _interpolate_value,
    _sampling_gap_threshold,
)


def _reference_best_stream_window(
    elapsed: list[float], values: list[float], duration_s: int, *, direction: str
) -> dict[str, float] | None:
    """Pre-optimization implementation, preserved as the behavior oracle."""
    if (
        duration_s <= 0
        or len(elapsed) != len(values)
        or len(elapsed) < 3
        or any(right <= left for left, right in zip(elapsed, elapsed[1:], strict=False))
    ):
        return None

    candidates: list[tuple[float, float]] = []
    gap_threshold = _sampling_gap_threshold(elapsed)
    for end_time in elapsed:
        if end_time - elapsed[0] < duration_s:
            continue
        window_start = end_time - duration_s
        available_s = end_time - window_start
        if available_s < duration_s * 0.75:
            continue

        integral = 0.0
        covered_s = 0.0
        invalid = False
        for left_time, right_time, left_value, right_value in zip(
            elapsed, elapsed[1:], values, values[1:], strict=False
        ):
            if right_time <= window_start or left_time >= end_time:
                continue
            if right_time - left_time > gap_threshold:
                continue
            segment_start = max(left_time, window_start)
            segment_end = min(right_time, end_time)
            if segment_end <= segment_start:
                continue
            segment_left = _interpolate_value(
                left_time, right_time, left_value, right_value, segment_start
            )
            segment_right = _interpolate_value(
                left_time, right_time, left_value, right_value, segment_end
            )
            if direction == "lower":
                if segment_left <= 0 or segment_right <= 0:
                    invalid = True
                    break
                integral += (segment_end - segment_start) * (
                    1.0 / segment_left + 1.0 / segment_right
                ) / 2.0
            else:
                integral += (segment_end - segment_start) * (
                    segment_left + segment_right
                ) / 2.0
            covered_s += segment_end - segment_start

        if invalid or covered_s < duration_s * 0.75 or integral <= 0:
            continue
        # Pace is seconds per kilometre. Integrate speed (km/s) over the
        # actually observed portions, then derive time / distance.
        average = covered_s / integral if direction == "lower" else integral / covered_s
        candidates.append((average, min(covered_s / duration_s, 1.0)))
    if not candidates:
        return None
    best = (
        min(candidates, key=lambda item: item[0])
        if direction == "lower"
        else max(candidates, key=lambda item: item[0])
    )
    return {
        "value": best[0],
        "coverage": best[1],
    }


def _series(
    seed: int, n: int, *, gaps: bool, negatives: bool
) -> tuple[list[float], list[float]]:
    rng = random.Random(seed)
    t = 0.0
    elapsed: list[float] = []
    values: list[float] = []
    for _ in range(n):
        t += rng.choice([1.0, 1.0, 1.0, 2.0] + ([30.0] if gaps else []))
        elapsed.append(t)
        values.append(rng.uniform(-0.5 if negatives else 0.5, 5.0))
    return elapsed, values


def _assert_matches_reference(
    candidate: Callable[..., dict[str, float] | None],
) -> None:
    for seed in range(25):
        for gaps in (False, True):
            for direction, negatives in (
                ("higher", False),
                ("higher", True),
                ("lower", False),
                ("lower", True),
            ):
                elapsed, values = _series(seed, 240, gaps=gaps, negatives=negatives)
                for duration in (30, 60, 120):
                    got = candidate(elapsed, values, duration, direction=direction)
                    want = _reference_best_stream_window(
                        elapsed, values, duration, direction=direction
                    )
                    context = (seed, gaps, direction, negatives, duration)
                    assert (got is None) == (want is None), context
                    if got is not None and want is not None:
                        assert got["value"] == pytest.approx(want["value"], rel=1e-9), context
                        assert got["coverage"] == pytest.approx(
                            want["coverage"], rel=1e-9
                        ), context


def test_fast_window_matches_reference() -> None:
    _assert_matches_reference(_best_stream_window)


@pytest.mark.parametrize(
    ("elapsed", "values", "duration", "direction", "expected_coverage"),
    [
        # A nonpositive endpoint outside the clipped window must not invalidate it.
        ([0.0, 10.0, 20.0], [-1.0, 9.0, 9.0], 15, "lower", 1.0),
        # The same interpolated boundary exactly at zero is invalid.
        ([0.0, 10.0, 20.0], [-1.0, 9.0, 9.0], 19, "lower", None),
        # A six-second gap leaves exactly the minimum 75 percent coverage.
        (
            [*[float(i) for i in range(11)], *[float(i) for i in range(16, 25)]],
            [3.0] * 20,
            24,
            "higher",
            0.75,
        ),
        # Nonpositive values bounded by gaps are skipped, not marked invalid.
        (
            [*[float(i) for i in range(19)], 24.0, *[float(i) for i in range(30, 49)]],
            [*[3.0] * 19, -1.0, *[3.0] * 19],
            48,
            "lower",
            0.75,
        ),
        ([0.0, 10.0, 20.0], [3.0, 0.0, 3.0], 20, "lower", None),
        ([0.0, 10.0, 20.0], [-1.0, 5.0, 5.0], 15, "higher", 1.0),
        # An end-aligned boundary excludes the invalid segment ending there.
        ([0.0, 10.0, 20.0, 30.0], [-1.0, 2.0, 2.0, 2.0], 20, "lower", 1.0),
        # Full-segment endpoints still pass through interpolation in the reference.
        # Catastrophic cancellation turns the 1e-12 right endpoint into zero.
        ([0.0, 1.0, 31.0, 61.0], [0.5, 1e6, 1e-12, 0.5], 61, "lower", None),
        # A non-finite contribution before the window must not poison its prefix sum.
        (
            [0.0, 1.0, *[float(i) for i in range(100, 111)]],
            [1e308, -1e308, *[3.0] * 11],
            10,
            "higher",
            0.8,
        ),
        # Finite contributions can overflow a historical float prefix too.
        (
            [0.0, 1.0, 2.0, 3.0, *[float(i) for i in range(100, 111)]],
            [*[6e307] * 4, *[3.0] * 11],
            10,
            "higher",
            0.8,
        ),
        # Seven seconds missing is just below the coverage cutoff.
        (
            [*[float(i) for i in range(11)], *[float(i) for i in range(17, 25)]],
            [3.0] * 19,
            24,
            "higher",
            None,
        ),
    ],
)
def test_reference_harness_covers_boundary_gaps_nonpositive_and_coverage(
    elapsed: list[float],
    values: list[float],
    duration: int,
    direction: str,
    expected_coverage: float | None,
) -> None:
    got = _best_stream_window(elapsed, values, duration, direction=direction)
    want = _reference_best_stream_window(elapsed, values, duration, direction=direction)
    assert (got is None) == (want is None)
    if got is not None and want is not None:
        assert got["value"] == pytest.approx(want["value"], rel=1e-9)
        assert got["coverage"] == pytest.approx(want["coverage"], rel=1e-9)
    if expected_coverage is None:
        assert got is None
    else:
        assert got is not None
        assert got["coverage"] == pytest.approx(expected_coverage)


def test_fast_window_is_linear_enough() -> None:
    elapsed = [float(i) for i in range(3600)]
    values = [3.0 + (i % 7) * 0.1 for i in range(3600)]
    started = time.perf_counter()
    for duration in (30, 60, 300, 600, 1200, 1800, 3600):
        _best_stream_window(elapsed, values, duration, direction="higher")
    assert time.perf_counter() - started < 1.0
