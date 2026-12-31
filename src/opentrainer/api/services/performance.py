"""Performance-domain services for persisted shape, prognosis, and curves."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from fractions import Fraction
from typing import Any

import pandas as pd

from opentrainer.analysis import constants as C
from opentrainer.analysis import db, metrics
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.analysis import (
    load_daily_analysis,
    require_analysis_current,
)
from opentrainer.config import Config

CURVE_METRICS: dict[str, dict[str, Any]] = {
    "pace": {
        "unit": "s/km",
        "column": "pace_s_per_km",
        "direction": "lower",
        "semantics": "best_sustained_integrated_pace",
    },
    "power": {
        "unit": "W",
        "column": "power_w",
        "direction": "higher",
        "semantics": "best_sustained_time_weighted_power",
    },
    "hr": {
        "unit": "bpm",
        "column": "hr",
        "direction": "higher",
        "semantics": "descriptive_max_sustained_time_weighted_hr",
    },
}
CURVE_WINDOWS_S = (30, 60, 300, 600, 1200, 1800, 3600)
PROGNOSIS_TARGETS: dict[str, tuple[str, float]] = {
    "3k": ("3 km", 3_000.0),
    "5k": ("5 km", 5_000.0),
    "10k": ("10 km", 10_000.0),
    "15k": ("15 km", 15_000.0),
    "HM": ("Half Marathon", 21_097.5),
    "M": ("Marathon", 42_195.0),
    "50k": ("50 km", 50_000.0),
    "100k": ("100 km", 100_000.0),
}


def _snapshot_missing() -> ApiError:
    return ApiError(
        "analysis_snapshot_missing",
        "Persisted analysis snapshots are not available for this endpoint.",
        status_code=409,
        details={
            "reason": "run_analysis_rebuild_before_reading_performance",
            "maintenance": "analysis_rebuild_required",
            "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
        },
    )


def _local_today() -> date:
    """Return the process-local calendar day used by analysis endpoints."""
    return datetime.now().astimezone().date()


def _with_interpretation(
    latest: dict[str, Any], history: list[dict[str, Any]]
) -> dict[str, Any]:
    """Add what a reader needs to make sense of the latest load figures.

    A bare `CTL 49` says nothing on its own. Two things make it legible, and
    both are cheap here because the full history is already in memory: where
    the value sits against this athlete's own all-time peak, and which
    interpretation band it falls in. Neither is inferred when the underlying
    value is missing — an absent CTL gets an absent maximum, not zero.
    """

    def peak(column: str) -> float | None:
        values = [
            float(row[column])
            for row in history
            if row.get(column) is not None and isinstance(row[column], (int, float))
        ]
        return max(values) if values else None

    enriched = dict(latest)
    enriched["ctl_max"] = peak("ctl")
    enriched["atl_max"] = peak("atl")
    enriched["tsb_band"] = C.band_for(latest.get("tsb"), C.TSB_BANDS)
    # A:C already has a band function that deliberately avoids an injury claim;
    # a second set of thresholds here would be one more thing to drift.
    enriched["ac_ratio_band"] = metrics.ac_workload_band(latest.get("ac_ratio"))
    return enriched


def performance_shape(
    config: Config, days: int = 90, as_of: date | None = None
) -> dict[str, Any]:
    resolved_as_of = as_of or _local_today()
    rows = load_daily_analysis(config, to_date=resolved_as_of)
    if not rows:
        raise _snapshot_missing()
    latest = rows[-1]
    start = resolved_as_of - timedelta(days=days - 1)
    points = [
        row
        for row in rows
        if start.isoformat() <= str(row["date"]) <= resolved_as_of.isoformat()
    ]
    return ensure_json_safe(
        {
            "from": start,
            "to": resolved_as_of,
            "as_of": resolved_as_of,
            "days": days,
            "source": "daily_analysis",
            "algorithm_version": latest["algorithm_version"],
            "latest": _with_interpretation(latest, rows),
            "points": points,
        }
    )


def _shape_context(config: Config, as_of: date) -> dict[str, Any]:
    rows = load_daily_analysis(config, to_date=as_of)
    latest = rows[-1] if rows else {}
    return ensure_json_safe(
        {
            "applied": False,
            "source": "daily_analysis",
            "effective_vo2max_shape": latest.get("effective_vo2max_shape"),
            "marathon_shape": latest.get("marathon_shape"),
            "value_pct": None,
            "reason": "shape_proxy_is_context_only_without_calibrated_race_model",
        }
    )


def _basis_row(rows: list[dict[str, Any]], target_m: float) -> dict[str, Any] | None:
    candidates = [row for row in rows if row.get("meters") and row.get("best_duration_s")]
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda row: abs(math.log(target_m / float(row["meters"]))),
    )


def _basis_distance(row: dict[str, Any]) -> float:
    return float(row.get("distance_m") or row["meters"])


def _prediction_quality(
    basis: dict[str, Any], target_m: float, as_of: date, *, extrapolated: bool = False
) -> dict[str, Any]:
    basis_date = date.fromisoformat(str(basis["achieved_on"]))
    age = (as_of - basis_date).days
    ratio = target_m / _basis_distance(basis)
    if extrapolated or ratio > 2.0 or ratio < 0.5:
        level = "extrapolated"
        reason = "target is outside the nearby observed distance range"
    elif age > 90:
        level = "stale"
        reason = "basis performance is older than 90 days"
    else:
        level = "good"
        reason = None
    return {"level": level, "basis_age_days": age, "distance_ratio": ratio, "reason": reason}


def _prediction_item(
    *,
    target_key: str,
    label: str,
    model: str,
    predicted_s: float,
    basis: dict[str, Any],
    quality: dict[str, Any],
    best_s: float | None = None,
    best_on: str | None = None,
) -> dict[str, Any]:
    return {
        "target_key": target_key,
        "label": label,
        "model": model,
        "predicted_s": predicted_s,
        # What the athlete has actually run at this distance, when they have.
        # A prediction shown beside the real result is the difference between
        # "trust me" and "here is how it compares to what you did".
        "best_s": best_s,
        "best_on": best_on,
        "basis": {
            "distance_key": basis["distance_key"],
            "activity_id": int(basis["activity_id"]),
            "date": basis["achieved_on"],
            "duration_s": basis["best_duration_s"],
        },
        "shape_adjustment_pct": None,
        "quality": quality,
    }


def _best_seconds(by_key: dict[str, Any], target_key: str) -> float | None:
    row = by_key.get(target_key)
    return None if row is None else float(row["best_duration_s"])


def _best_date(by_key: dict[str, Any], target_key: str) -> str | None:
    row = by_key.get(target_key)
    return None if row is None else str(row["achieved_on"])


def prognosis(config: Config, as_of: date | None = None) -> dict[str, Any]:
    resolved_as_of = as_of or _local_today()
    activities = db.load_activities(config)
    if not activities.empty:
        local_dates = pd.to_datetime(activities["local_date"], errors="coerce").dt.date
        activities = activities[local_dates.notna() & (local_dates <= resolved_as_of)]
    runs = activities[activities["sport"].isin(C.RUN_SPORTS)].copy()
    runs = runs[(runs["distance_m"] > 0) & (runs["duration_s"] > 0)]
    pb = metrics.pbs_by_distance(runs, distances=C.EXTENDED_DISTANCES)
    if pb.empty:
        return ensure_json_safe(
            {
                "as_of": resolved_as_of,
                "items": [],
                "shape_adjustment": _shape_context(config, resolved_as_of),
                "quality": {"level": "insufficient", "sample_count": 0, "reason": "no_run_bests"},
            }
        )
    pb_rows = pb.to_dict(orient="records")
    by_key = {str(row["distance_key"]): row for row in pb_rows}
    items: list[dict[str, Any]] = []

    standard_keys = tuple(key for key in C.DISTANCE_BY_KEY if key in by_key)
    standard_seconds = {key: float(by_key[key]["best_duration_s"]) for key in standard_keys}
    if standard_seconds:
        for prediction in metrics.race_predict_models(standard_seconds, targets=standard_keys):
            basis = _basis_row(pb_rows, C.DISTANCE_BY_KEY[prediction.target_key].meters)
            assert basis is not None
            quality = _prediction_quality(
                basis, C.DISTANCE_BY_KEY[prediction.target_key].meters, resolved_as_of
            )
            items.append(
                _prediction_item(
                    target_key=prediction.target_key,
                    label=PROGNOSIS_TARGETS[prediction.target_key][0],
                    model=prediction.model,
                    predicted_s=float(prediction.predicted_s),
                    basis=basis,
                    quality=quality,
                    best_s=_best_seconds(by_key, prediction.target_key),
                    best_on=_best_date(by_key, prediction.target_key),
                )
            )

    for target_key, (label, target_m) in PROGNOSIS_TARGETS.items():
        if target_key in C.DISTANCE_BY_KEY:
            continue
        basis = _basis_row(pb_rows, target_m)
        if basis is None:
            continue
        predicted = (
            float(basis["best_duration_s"])
            * (target_m / _basis_distance(basis)) ** C.RIEGEL_EXPONENT
        )
        items.append(
            _prediction_item(
                target_key=target_key,
                label=label,
                model="riegel",
                predicted_s=predicted,
                basis=basis,
                quality=_prediction_quality(
                    basis,
                    target_m,
                    resolved_as_of,
                    extrapolated=target_key in {"50k", "100k"},
                ),
            )
        )
    return ensure_json_safe(
        {
            "as_of": resolved_as_of,
            "items": items,
            "shape_adjustment": _shape_context(config, resolved_as_of),
            "quality": {"level": "good", "sample_count": len(pb_rows), "reason": None},
        }
    )


def performance_curves(
    config: Config, metric: str, days: int = 90, as_of: date | None = None
) -> dict[str, Any]:
    if metric not in CURVE_METRICS:
        raise ApiError(
            "invalid_curve_metric",
            "Unsupported performance curve metric.",
            status_code=400,
            details={"allowed": sorted(CURVE_METRICS)},
        )
    curve = CURVE_METRICS[metric]
    resolved_as_of = as_of or _local_today()
    require_analysis_current(config, to_date=resolved_as_of, include_daily=True)
    start = resolved_as_of - timedelta(days=days - 1)
    activities = db.load_activities(config)
    if not activities.empty:
        local_dates = pd.to_datetime(activities["local_date"], errors="coerce").dt.date
        activities = activities[local_dates.notna() & (local_dates <= resolved_as_of)]
    if activities.empty:
        return ensure_json_safe(
            {
                "metric": metric,
                "unit": curve["unit"],
                "days": days,
                "from": start,
                "to": resolved_as_of,
                "as_of": resolved_as_of,
                "better_direction": curve["direction"],
                "semantics": curve["semantics"],
                "points": [],
                "quality": {"level": "insufficient", "sample_count": 0, "reason": "no_activities"},
            }
        )
    window = activities[
        (activities["local_date"] >= start) & (activities["local_date"] <= resolved_as_of)
    ]
    candidates_by_duration: dict[int, list[dict[str, Any]]] = {}
    stream_activity_count = 0
    gap_count = 0
    gap_activity_count = 0
    for row in window.to_dict(orient="records"):
        if metric == "pace" and row["sport"] not in C.RUN_SPORTS:
            continue
        records = db.load_activity_records(config, int(row["activity_id"]))
        if records.empty or curve["column"] not in records.columns:
            continue
        records = records[["elapsed_s", curve["column"]]].copy()
        records["elapsed_s"] = pd.to_numeric(records["elapsed_s"], errors="coerce")
        records[curve["column"]] = pd.to_numeric(records[curve["column"]], errors="coerce")
        records = records.dropna().sort_values("elapsed_s")
        if records.empty:
            continue
        stream_activity_count += 1
        elapsed = [float(value) for value in records["elapsed_s"]]
        values = [float(value) for value in records[curve["column"]]]
        activity_gap_count = _sampling_gap_count(elapsed)
        gap_count += activity_gap_count
        gap_activity_count += int(activity_gap_count > 0)
        for duration_s in CURVE_WINDOWS_S:
            candidate = _best_stream_window(
                elapsed,
                values,
                duration_s,
                direction=str(curve["direction"]),
            )
            if candidate is None:
                continue
            candidates_by_duration.setdefault(duration_s, []).append(
                {
                    "date": row["local_date"],
                    "activity_id": int(row["activity_id"]),
                    "distance_m": row.get("distance_m"),
                    "best_value": candidate["value"],
                    "value": candidate["value"],
                    "coverage": candidate["coverage"],
                    "duration_s": duration_s,
                }
            )
    points: list[dict[str, Any]] = []
    for _duration_s, candidates in candidates_by_duration.items():
        best = (
            min(candidates, key=lambda point: float(point["best_value"]))
            if curve["direction"] == "lower"
            else max(candidates, key=lambda point: float(point["best_value"]))
        )
        points.append(best)
    points.sort(key=lambda point: int(point["duration_s"]))
    return ensure_json_safe(
        {
            "metric": metric,
            "unit": curve["unit"],
            "days": days,
            "from": start,
            "to": resolved_as_of,
            "as_of": resolved_as_of,
            "better_direction": curve["direction"],
            "semantics": curve["semantics"],
            "points": points,
            "quality": {
                "level": "sufficient" if len(points) >= 2 else "insufficient",
                "sample_count": len(points),
                "stream_activity_count": stream_activity_count,
                "gap_count": gap_count,
                "gap_activity_count": gap_activity_count,
                "reason": None if points else "no_stream_windows",
            },
        }
    )


def _best_stream_window(
    elapsed: list[float], values: list[float], duration_s: int, *, direction: str
) -> dict[str, float] | None:
    if (
        duration_s <= 0
        or len(elapsed) != len(values)
        or len(elapsed) < 3
        or any(right <= left for left, right in zip(elapsed, elapsed[1:], strict=False))
    ):
        return None

    gap_threshold = _sampling_gap_threshold(elapsed)
    segment_count = len(elapsed) - 1
    # Prefix sums make each window O(1) after its clipped leading segment;
    # the monotonically advancing start index keeps the full search O(n).
    prefix_finite_integral = [Fraction(0)] * (segment_count + 1)
    prefix_coverage = [0.0] * (segment_count + 1)
    prefix_nonpositive = [0] * (segment_count + 1)
    prefix_nan = [0] * (segment_count + 1)
    prefix_positive_infinity = [0] * (segment_count + 1)
    prefix_negative_infinity = [0] * (segment_count + 1)
    for index in range(segment_count):
        left_time = elapsed[index]
        right_time = elapsed[index + 1]
        segment_duration = right_time - left_time
        integral = 0.0
        coverage = 0.0
        nonpositive = 0
        if segment_duration <= gap_threshold:
            left_value = values[index]
            right_value = values[index + 1]
            segment_left = _interpolate_value(
                left_time, right_time, left_value, right_value, left_time
            )
            segment_right = _interpolate_value(
                left_time, right_time, left_value, right_value, right_time
            )
            coverage = segment_duration
            if direction == "lower":
                if segment_left <= 0 or segment_right <= 0:
                    nonpositive = 1
                    coverage = 0.0
                else:
                    integral = segment_duration * (
                        1.0 / segment_left + 1.0 / segment_right
                    ) / 2.0
            else:
                integral = segment_duration * (segment_left + segment_right) / 2.0
        finite_fraction = (
            Fraction.from_float(integral) if math.isfinite(integral) else Fraction(0)
        )
        prefix_finite_integral[index + 1] = (
            prefix_finite_integral[index] + finite_fraction
        )
        prefix_coverage[index + 1] = prefix_coverage[index] + coverage
        prefix_nonpositive[index + 1] = prefix_nonpositive[index] + nonpositive
        prefix_nan[index + 1] = prefix_nan[index] + int(math.isnan(integral))
        prefix_positive_infinity[index + 1] = prefix_positive_infinity[index] + int(
            integral == math.inf
        )
        prefix_negative_infinity[index + 1] = prefix_negative_infinity[index] + int(
            integral == -math.inf
        )

    def clipped_segment(
        segment: int, window_start: float, window_end: float
    ) -> tuple[float, float, bool]:
        left_time = elapsed[segment]
        right_time = elapsed[segment + 1]
        if right_time - left_time > gap_threshold:
            return 0.0, 0.0, False
        segment_start = max(left_time, window_start)
        segment_end = min(right_time, window_end)
        if segment_end <= segment_start:
            return 0.0, 0.0, False
        left_value = values[segment]
        right_value = values[segment + 1]
        segment_left = _interpolate_value(
            left_time, right_time, left_value, right_value, segment_start
        )
        segment_right = _interpolate_value(
            left_time, right_time, left_value, right_value, segment_end
        )
        segment_duration = segment_end - segment_start
        if direction == "lower":
            if segment_left <= 0 or segment_right <= 0:
                return 0.0, 0.0, True
            return (
                segment_duration * (1.0 / segment_left + 1.0 / segment_right) / 2.0,
                segment_duration,
                False,
            )
        return (
            segment_duration * (segment_left + segment_right) / 2.0,
            segment_duration,
            False,
        )

    candidates: list[tuple[float, float]] = []
    start_segment = 0
    for end_index, end_time in enumerate(elapsed):
        if end_time - elapsed[0] < duration_s:
            continue
        window_start = end_time - duration_s
        while (
            start_segment < segment_count
            and elapsed[start_segment + 1] <= window_start
        ):
            start_segment += 1

        integral, covered_s, invalid = clipped_segment(
            start_segment, window_start, end_time
        )
        first_full_segment = start_segment + 1
        if not invalid and end_index > first_full_segment:
            if (
                direction == "lower"
                and prefix_nonpositive[end_index]
                - prefix_nonpositive[first_full_segment]
                > 0
            ):
                invalid = True
            else:
                exact_integral = (
                    prefix_finite_integral[end_index]
                    - prefix_finite_integral[first_full_segment]
                )
                try:
                    finite_range_integral = float(exact_integral)
                except OverflowError:
                    finite_range_integral = math.inf if exact_integral > 0 else -math.inf
                integral += finite_range_integral
                nan_count = prefix_nan[end_index] - prefix_nan[first_full_segment]
                positive_infinity_count = (
                    prefix_positive_infinity[end_index]
                    - prefix_positive_infinity[first_full_segment]
                )
                negative_infinity_count = (
                    prefix_negative_infinity[end_index]
                    - prefix_negative_infinity[first_full_segment]
                )
                if (
                    math.isnan(integral)
                    or nan_count > 0
                    or (positive_infinity_count > 0 and negative_infinity_count > 0)
                    or (integral == math.inf and negative_infinity_count > 0)
                    or (integral == -math.inf and positive_infinity_count > 0)
                ):
                    integral = math.nan
                elif positive_infinity_count > 0:
                    integral = math.inf
                elif negative_infinity_count > 0:
                    integral = -math.inf
                covered_s += (
                    prefix_coverage[end_index] - prefix_coverage[first_full_segment]
                )

        if invalid or covered_s < duration_s * 0.75 or integral <= 0:
            continue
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


def _sampling_gap_threshold(elapsed: list[float]) -> float:
    deltas = sorted(
        right - left
        for left, right in zip(elapsed, elapsed[1:], strict=False)
        if right > left
    )
    if not deltas:
        return float("inf")
    median = deltas[(len(deltas) - 1) // 2]
    return min(max(5.0, median * 3.0), 30.0)


def _interpolate_value(
    left_time: float,
    right_time: float,
    left_value: float,
    right_value: float,
    target: float,
) -> float:
    if right_time == left_time:
        return float(right_value)
    fraction = (target - left_time) / (right_time - left_time)
    return float(left_value + fraction * (right_value - left_value))


def _sampling_gap_count(elapsed: list[float]) -> int:
    threshold = _sampling_gap_threshold(elapsed)
    return sum(
        int(right - left > threshold)
        for left, right in zip(elapsed, elapsed[1:], strict=False)
    )
