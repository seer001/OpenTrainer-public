"""Pure stream-based TRIMP v2 calculation.

The function in this module has no database or application dependencies. Stream
timestamps are seconds relative to the activity start; callers decide how to
load and normalize activity-record rows before passing them here.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from opentrainer.analysis import constants as C

StreamSample = tuple[float, float | None]
StreamProvider = Callable[[int], Iterable[StreamSample] | None]

STREAM_GAP_CAP_S = 10.0
STREAM_MIN_COVERAGE = 0.8


@dataclass(frozen=True)
class TrimpStreamResult:
    """TRIMP value plus the method/provenance needed by downstream snapshots."""

    value: float
    method: str
    coverage: float
    version: str


def _result(value: float, method: str, coverage: float) -> TrimpStreamResult:
    return TrimpStreamResult(
        value=float(value),
        method=method,
        coverage=float(max(0.0, min(1.0, coverage))),
        version=C.TRIMP_ALGORITHM_VERSION,
    )


def _finite_float(value: float | None) -> float | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def average_hr_trimp(
    duration_s: float,
    avg_hr: float | None,
    rest_hr: float,
    max_hr: float,
    gender: str,
) -> float:
    avg = _finite_float(avg_hr)
    duration = _finite_float(duration_s)
    if avg is None or duration is None or duration <= 0:
        return 0.0
    k, b = C.TRIMP_COEFF.get(gender or C.DEFAULT_GENDER, C.TRIMP_COEFF[C.DEFAULT_GENDER])
    hrr = (avg - rest_hr) / (max_hr - rest_hr)
    hrr = min(1.0, max(0.0, hrr))
    return (duration / 60.0) * hrr * k * math.exp(b * hrr)


def _normalized_samples(samples: Iterable[StreamSample] | None) -> list[StreamSample]:
    normalized: list[StreamSample] = []
    for sample in samples or ():
        try:
            timestamp, heart_rate = sample
        except (TypeError, ValueError):
            continue
        ts = _finite_float(timestamp)
        if ts is None:
            continue
        normalized.append((ts, _finite_float(heart_rate)))
    return sorted(normalized, key=lambda item: item[0])


def trimp_from_stream(
    samples: Iterable[StreamSample] | None,
    *,
    duration_s: float,
    avg_hr: float | None,
    rest_hr: float | None,
    max_hr: float | None,
    gender: str = C.DEFAULT_GENDER,
    min_coverage: float = STREAM_MIN_COVERAGE,
) -> TrimpStreamResult:
    """Calculate TRIMP from HR samples, falling back when coverage is low.

    Each valid interval uses the current sample's HR until the next sample.
    Non-positive intervals are ignored. Intervals longer than ten seconds
    contribute and count toward coverage as ten seconds, preventing a sensor
    outage from inflating the load. Coverage is the capped valid duration over
    the activity duration; 80% is required for the stream result.
    """

    duration = _finite_float(duration_s)
    rest = _finite_float(rest_hr)
    maximum = _finite_float(max_hr)
    if not 0.0 <= min_coverage <= 1.0:
        raise ValueError("min_coverage must be between 0 and 1")
    if duration is None or duration <= 0 or rest is None or maximum is None or maximum <= rest:
        return _result(0.0, "invalid_inputs", 0.0)

    normalized = _normalized_samples(samples)
    valid_hrs = [hr for _, hr in normalized if hr is not None]
    fallback_avg = _finite_float(avg_hr)
    if fallback_avg is None and valid_hrs:
        fallback_avg = sum(valid_hrs) / len(valid_hrs)

    covered_s = 0.0
    stream_value = 0.0
    first_timestamp = normalized[0][0] if normalized else None
    if first_timestamp is not None and len(normalized) >= 2:
        k, b = C.TRIMP_COEFF.get(
            gender or C.DEFAULT_GENDER, C.TRIMP_COEFF[C.DEFAULT_GENDER]
        )
        for (current_ts, current_hr), (next_ts, next_hr) in zip(
            normalized, normalized[1:], strict=False
        ):
            left = max(0.0, min(duration, current_ts - first_timestamp))
            right = max(0.0, min(duration, next_ts - first_timestamp))
            raw_delta_s = right - left
            if raw_delta_s <= 0 or current_hr is None or next_hr is None:
                continue
            delta_s = min(raw_delta_s, STREAM_GAP_CAP_S)
            covered_s += delta_s
            hrr = (current_hr - rest) / (maximum - rest)
            hrr = min(1.0, max(0.0, hrr))
            stream_value += (delta_s / 60.0) * hrr * k * math.exp(b * hrr)

    coverage = min(1.0, covered_s / duration)
    if coverage < min_coverage:
        if fallback_avg is None:
            return _result(0.0, "invalid_inputs", coverage)
        return _result(
            average_hr_trimp(duration, fallback_avg, rest, maximum, gender),
            "average_hr_fallback",
            coverage,
        )
    return _result(stream_value, "stream", coverage)
