"""Allowlisted, descriptive report services."""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from opentrainer.analysis import constants as C
from opentrainer.analysis import db, weeks
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.schemas.reports import AnovaRequest, HistogramRequest, TrendRequest
from opentrainer.config import Config

BUCKETS = frozenset({"day", "week", "month", "year"})
VALID_GROUPS = frozenset({"all", *C.GROUP_ORDER})


@dataclass(frozen=True)
class MetricSpec:
    name: str
    column: str
    unit: str
    aggregation: str
    valid_groups: tuple[str, ...]


_GROUPS = ("all", *C.GROUP_ORDER)
METRIC_REGISTRY: dict[str, MetricSpec] = {
    "distance": MetricSpec("distance", "distance_km", "km", "sum", _GROUPS),
    "duration": MetricSpec("duration", "duration_h", "h", "sum", _GROUPS),
    "load": MetricSpec("load", "load", "TRIMP", "sum", _GROUPS),
    "pace": MetricSpec("pace", "pace_s_per_km", "s/km", "mean", ("all", "run")),
    "hr": MetricSpec("hr", "avg_hr", "bpm", "mean", _GROUPS),
    "power": MetricSpec("power", "power_w", "W", "mean", ("all", "run", "cycle")),
}


def metric_registry() -> dict[str, Any]:
    return ensure_json_safe(
        {
            "items": [
                {
                    "name": spec.name,
                    "unit": spec.unit,
                    "aggregation": spec.aggregation,
                    "valid_groups": list(spec.valid_groups),
                }
                for spec in METRIC_REGISTRY.values()
            ]
        }
    )


def _spec(metric: str) -> MetricSpec:
    try:
        return METRIC_REGISTRY[metric]
    except KeyError as exc:
        raise ApiError(
            "invalid_report_metric",
            "Unsupported report metric.",
            status_code=400,
            details={"allowed": sorted(METRIC_REGISTRY)},
        ) from exc


def _validate_bucket(bucket: str) -> None:
    if bucket not in BUCKETS:
        raise ApiError(
            "invalid_report_bucket",
            "Unsupported report bucket.",
            status_code=400,
            details={"allowed": sorted(BUCKETS)},
        )


def _validate_group(group: str, spec: MetricSpec) -> None:
    if group not in VALID_GROUPS:
        raise ApiError(
            "invalid_report_group",
            "Unsupported report sport group.",
            status_code=400,
            details={"allowed": sorted(VALID_GROUPS)},
        )
    if group not in spec.valid_groups:
        raise ApiError(
            "invalid_report_group",
            "This metric is not valid for the requested sport group.",
            status_code=400,
            details={"metric": spec.name, "allowed": list(spec.valid_groups)},
        )


def _report_frame(config: Config) -> pd.DataFrame:
    activities = db.load_activities(config).copy()
    if activities.empty:
        return pd.DataFrame(
            columns=[
                "local_date",
                "group",
                *(spec.column for spec in METRIC_REGISTRY.values()),
            ]
        )
    with db.connect(config) as conn:
        try:
            analysis = pd.read_sql("SELECT activity_id, trimp FROM activity_analysis", conn)
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower():
                raise
            analysis = pd.DataFrame(columns=["activity_id", "trimp"])
        try:
            # `load_activities` is shared by every analysis path and does not
            # carry these; joining them here rather than widening it keeps the
            # cost with the one consumer that needs them.
            power = pd.read_sql(
                "SELECT id AS activity_id, avg_power_w, np_power_w, weather_temp_c "
                "FROM activities",
                conn,
            )
        except sqlite3.OperationalError as exc:
            if "no such column" not in str(exc).lower():
                raise
            power = pd.DataFrame(
                columns=["activity_id", "avg_power_w", "np_power_w", "weather_temp_c"]
            )
    frame = activities.merge(analysis, on="activity_id", how="left")
    frame = frame.merge(power, on="activity_id", how="left")
    frame["group"] = frame["sport"].map(C.sport_group).fillna("other")
    frame["distance_km"] = pd.to_numeric(frame["distance_m"], errors="coerce") / 1000.0
    frame["duration_h"] = pd.to_numeric(frame["duration_s"], errors="coerce") / 3600.0
    frame["load"] = (
        pd.to_numeric(frame["trimp"], errors="coerce")
        .combine_first(pd.to_numeric(frame["exercise_load"], errors="coerce"))
        .combine_first(pd.to_numeric(frame["tss"], errors="coerce"))
    )
    frame["pace_s_per_km"] = pd.to_numeric(frame["duration_s"], errors="coerce").div(
        pd.to_numeric(frame["distance_km"], errors="coerce")
    )
    frame["power_w"] = pd.to_numeric(frame["np_power_w"], errors="coerce").combine_first(
        pd.to_numeric(frame["avg_power_w"], errors="coerce")
    )
    frame["avg_hr"] = pd.to_numeric(frame["avg_hr"], errors="coerce")
    frame["local_date"] = pd.to_datetime(frame["local_date"], errors="coerce").dt.date
    frame["temperature_band"] = _temperature_bands(frame.get("weather_temp_c"))
    return frame


# Six bands rather than a continuous axis: the question is "how much does heat
# cost me?", and an answer per degree is noise at this sample size. The
# boundaries are round numbers a reader already thinks in.
_TEMPERATURE_BANDS: tuple[tuple[float, float, str], ...] = (
    (-99.0, 5.0, "cold"),
    (5.0, 12.0, "cool"),
    (12.0, 18.0, "mild"),
    (18.0, 24.0, "warm"),
    (24.0, 30.0, "hot"),
    (30.0, 99.0, "very_hot"),
)


def _temperature_bands(values: pd.Series | None) -> pd.Series:
    """Label each activity by the temperature it was run in, or leave it out.

    An activity with no reading is unbanded rather than assigned to a middle
    band, so a comparison never silently includes runs whose conditions are
    unknown.
    """
    if values is None:
        return pd.Series(dtype="object")
    numeric = pd.to_numeric(values, errors="coerce")

    def band(value: float) -> str | None:
        if pd.isna(value):
            return None
        for low, high, label in _TEMPERATURE_BANDS:
            if low <= value < high:
                return label
        return None

    return numeric.map(band)


TEMPERATURE_BAND_ORDER: tuple[str, ...] = tuple(label for _, _, label in _TEMPERATURE_BANDS)


def _filtered_frame(
    config: Config,
    metric: str,
    group: str,
    from_date: date | None,
    to_date: date | None,
) -> tuple[MetricSpec, pd.DataFrame, date | None, date | None]:
    spec = _spec(metric)
    _validate_group(group, spec)
    if from_date and to_date and from_date > to_date:
        raise ApiError(
            "invalid_date_range",
            "The from date must not be later than the to date.",
            status_code=400,
        )
    frame = _report_frame(config)
    if group != "all":
        frame = frame[frame["group"] == group]
    if from_date is not None:
        frame = frame[frame["local_date"] >= from_date]
    if to_date is not None:
        frame = frame[frame["local_date"] <= to_date]
    resolved_from = from_date
    resolved_to = to_date
    if not frame.empty:
        dates = frame["local_date"].dropna()
        if resolved_from is None and not dates.empty:
            resolved_from = min(dates)
        if resolved_to is None and not dates.empty:
            resolved_to = max(dates)
    return spec, frame, resolved_from, resolved_to


def _bucket_key(value: date, bucket: str, week_start: weeks.WeekStart) -> str:
    """Stable key for the period a date falls in.

    A week is keyed by the date it starts on rather than by its ISO number.
    `2026-W35` is defined against Monday, so under a Sunday-start convention the
    number names a different span than the one being reported — wrong in exactly
    the case the setting exists for.
    """
    if bucket == "day":
        return value.isoformat()
    if bucket == "week":
        return weeks.week_key(value, week_start)
    timestamp = pd.Timestamp(value)
    if bucket == "month":
        return timestamp.strftime("%Y-%m")
    return timestamp.strftime("%Y")


def _aggregate_value(values: pd.Series, aggregation: str) -> float:
    if aggregation == "sum":
        return float(values.sum())
    if aggregation == "median":
        return float(values.median())
    return float(values.mean())


def _bucket_rows(
    frame: pd.DataFrame,
    spec: MetricSpec,
    bucket: str,
    week_start: weeks.WeekStart = weeks.DEFAULT_WEEK_START,
) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    values = pd.to_numeric(frame[spec.column], errors="coerce")
    valid = frame.loc[values.notna()].copy()
    valid["_value"] = values.loc[values.notna()]
    if valid.empty:
        return []
    valid["_bucket"] = valid["local_date"].map(
        lambda value: _bucket_key(value, bucket, week_start)
    )
    rows: list[dict[str, Any]] = []
    for bucket_key, group in valid.groupby("_bucket", sort=True):
        group_values = pd.to_numeric(group["_value"], errors="coerce").dropna()
        rows.append(
            {
                "bucket": str(bucket_key),
                "start": _bucket_start(str(bucket_key), bucket),
                "end": _bucket_end(str(bucket_key), bucket),
                "value": _aggregate_value(group_values, spec.aggregation),
                "count": int(group_values.size),
                "median": float(group_values.median()),
                "p10": float(group_values.quantile(0.10)),
                "p90": float(group_values.quantile(0.90)),
                "minimum": float(group_values.min()),
                "maximum": float(group_values.max()),
            }
        )
    return rows


def _summary(values: pd.Series) -> dict[str, float | None]:
    values = pd.to_numeric(values, errors="coerce").dropna()
    if values.empty:
        return {"median": None, "p10": None, "p90": None}
    return {
        "median": float(values.median()),
        "p10": float(values.quantile(0.10)),
        "p90": float(values.quantile(0.90)),
    }


def _coverage(frame: pd.DataFrame, column: str) -> dict[str, Any]:
    expected = int(len(frame))
    samples = int(pd.to_numeric(frame[column], errors="coerce").notna().sum()) if expected else 0
    if expected == 0 or samples == 0:
        return {
            "state": "missing",
            "ratio": None if expected == 0 else 0.0,
            "sample_count": samples,
            "expected_count": expected,
            "reason": "no_data",
        }
    ratio = samples / expected
    return {
        "state": "current" if samples == expected else "partial",
        "ratio": ratio,
        "sample_count": samples,
        "expected_count": expected,
        "reason": None if samples == expected else "metric_values_incomplete",
    }


def _histogram_rows(
    frame: pd.DataFrame, spec: MetricSpec, requested_bins: int | None
) -> tuple[list[dict[str, Any]], str]:
    values = pd.to_numeric(frame[spec.column], errors="coerce").dropna().astype(float)
    if values.empty:
        return [], "insufficient_data"
    minimum = float(values.min())
    maximum = float(values.max())
    if minimum == maximum:
        padding = max(abs(minimum) * 0.05, 0.5)
        lower = max(0.0, minimum - padding)
        upper = maximum + padding
        return [
            {
                "bucket": f"{lower:.3g}–{upper:.3g}",
                "lower": lower,
                "upper": upper,
                "value": minimum,
                "count": int(values.size),
                "minimum": minimum,
                "maximum": maximum,
            }
        ], "constant_fallback"

    if requested_bins is not None:
        bin_count = requested_bins
        method = "requested"
    else:
        q1 = float(values.quantile(0.25))
        q3 = float(values.quantile(0.75))
        iqr = q3 - q1
        width = 2.0 * iqr / (float(values.size) ** (1.0 / 3.0))
        if iqr > 0 and width > 0:
            bin_count = math.ceil((maximum - minimum) / width)
            method = "freedman_diaconis"
        else:
            bin_count = max(2, round(math.sqrt(values.size)))
            method = "sqrt_fallback"
        bin_count = min(max(bin_count, 2), 50)

    step = (maximum - minimum) / bin_count
    rows: list[dict[str, Any]] = []
    for index in range(bin_count):
        lower = minimum + index * step
        upper = maximum if index == bin_count - 1 else minimum + (index + 1) * step
        if index == bin_count - 1:
            selected = values[(values >= lower) & (values <= upper)]
        else:
            selected = values[(values >= lower) & (values < upper)]
        rows.append(
            {
                "bucket": f"{lower:.3g}–{upper:.3g}",
                "lower": lower,
                "upper": upper,
                "value": (lower + upper) / 2.0,
                "count": int(selected.size),
                "minimum": float(selected.min()) if not selected.empty else None,
                "maximum": float(selected.max()) if not selected.empty else None,
            }
        )
    return rows, method


def _bucket_start(bucket: str, bucket_kind: str) -> date:
    if bucket_kind in ("day", "week"):
        # Both are already keyed by their first date.
        return date.fromisoformat(bucket)
    if bucket_kind == "month":
        return date.fromisoformat(f"{bucket}-01")
    return date(int(bucket), 1, 1)


def _bucket_end(bucket: str, bucket_kind: str) -> date:
    start = _bucket_start(bucket, bucket_kind)
    if bucket_kind == "day":
        return start
    if bucket_kind == "week":
        return start + timedelta(days=6)
    if bucket_kind == "month":
        following = (start + timedelta(days=32)).replace(day=1)
        return following - timedelta(days=1)
    return date(start.year, 12, 31)


def _trend(
    points: list[dict[str, Any]],
    *,
    bucket: str,
    slope_unit: str,
) -> dict[str, Any]:
    if len(points) < 3:
        return {
            "direction": "unknown",
            "slope": None,
            "slope_unit": slope_unit,
            "reason": "insufficient_buckets_for_trend",
        }
    values = [float(point["value"]) for point in points]
    if slope_unit == "per_day":
        starts = [_bucket_start(str(point["bucket"]), bucket) for point in points]
        first = starts[0]
        positions = [float((value - first).days) for value in starts]
    else:
        positions = [float(index) for index in range(len(values))]
    x_mean = sum(positions) / len(positions)
    y_mean = sum(values) / len(values)
    denominator = sum((position - x_mean) ** 2 for position in positions)
    if denominator <= 0:
        return {
            "direction": "unknown",
            "slope": None,
            "slope_unit": slope_unit,
            "reason": "insufficient_elapsed_time_for_trend",
        }
    slope = (
        sum(
            (position - x_mean) * (value - y_mean)
            for position, value in zip(positions, values, strict=True)
        )
        / denominator
    )
    direction = "up" if slope > 0 else "down" if slope < 0 else "flat"
    return {
        "direction": direction,
        "slope": slope,
        "slope_unit": slope_unit,
        "reason": None,
    }


def trend(config: Config, request: TrendRequest) -> dict[str, Any]:
    _validate_bucket(request.bucket)
    week_start = db.load_week_start(config)
    spec, frame, resolved_from, resolved_to = _filtered_frame(
        config, request.metric, request.group, request.from_date, request.to_date
    )
    rows = _bucket_rows(frame, spec, request.bucket, week_start)
    distribution = _summary(frame[spec.column] if not frame.empty else pd.Series(dtype=float))
    return ensure_json_safe(
        {
            "metric": spec.name,
            "unit": spec.unit,
            "aggregation": spec.aggregation,
            "group": request.group,
            "bucket": request.bucket,
            "week_start": week_start,
            "from": resolved_from,
            "to": resolved_to,
            "points": rows,
            **distribution,
            "trend": _trend(
                rows,
                bucket=request.bucket,
                slope_unit=request.slope_unit,
            )
            if rows
            else {
                "direction": "unknown",
                "slope": None,
                "slope_unit": request.slope_unit,
                "reason": "no_data",
            },
            "quality": {
                "sample_count": int(frame[spec.column].notna().sum()) if not frame.empty else 0,
                "bucket_count": len(rows),
                "level": "sufficient" if rows else "insufficient",
            },
            "coverage": _coverage(frame, spec.column),
            "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
            "missing_reason": None if rows else "no_data",
        }
    )


def histogram(config: Config, request: HistogramRequest) -> dict[str, Any]:
    spec, frame, resolved_from, resolved_to = _filtered_frame(
        config, request.metric, request.group, request.from_date, request.to_date
    )
    rows, bin_method = _histogram_rows(frame, spec, request.bins)
    if request.hide_empty:
        rows = [row for row in rows if int(row["count"]) > 0]
    return ensure_json_safe(
        {
            "metric": spec.name,
            "unit": spec.unit,
            "aggregation": spec.aggregation,
            "group": request.group,
            "bin_method": bin_method,
            "bucket_count": len(rows),
            "from": resolved_from,
            "to": resolved_to,
            "buckets": rows,
            "quality": {
                "sample_count": int(frame[spec.column].notna().sum()) if not frame.empty else 0,
                "bucket_count": len(rows),
                "level": "sufficient" if rows else "insufficient",
            },
            "coverage": _coverage(frame, spec.column),
            "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
            "missing_reason": None if rows else "no_data",
        }
    )


def _anova_stats(group: str, values: pd.Series) -> dict[str, Any]:
    # dropna() alone is not enough: pace is duration / distance, so an activity
    # with a duration and no distance — a strength session, an indoor row —
    # yields inf, which survives dropna() and makes every quantile infinite.
    # The response then fails JSON encoding rather than reporting a group.
    values = pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if values.empty:
        return {
            "group": group,
            "count": 0,
            "minimum": None,
            "q1": None,
            "median": None,
            "q3": None,
            "maximum": None,
            "mean": None,
            "p10": None,
            "p90": None,
        }
    return {
        "group": group,
        "count": int(values.size),
        "minimum": float(values.min()),
        "q1": float(values.quantile(0.25)),
        "median": float(values.median()),
        "q3": float(values.quantile(0.75)),
        "maximum": float(values.max()),
        "mean": float(values.mean()),
        "p10": float(values.quantile(0.10)),
        "p90": float(values.quantile(0.90)),
    }


def group_comparison(config: Config, request: AnovaRequest) -> dict[str, Any]:
    # Comparing sports means looking at all of them; comparing temperature
    # bands only makes sense inside one, since "how much does heat cost me"
    # is a question about running, not about running and swimming together.
    scope = "all" if request.group_by == "sport_group" else request.group
    spec, frame, resolved_from, resolved_to = _filtered_frame(
        config, request.metric, scope, request.from_date, request.to_date
    )
    if request.group_by not in {"sport_group", "temperature_band"}:
        raise ApiError(
            "invalid_report_group_by",
            "Only sport_group and temperature_band descriptive grouping are supported.",
            status_code=400,
            details={"allowed": ["sport_group", "temperature_band"]},
        )
    if request.group_by == "temperature_band":
        column, allowed = "temperature_band", TEMPERATURE_BAND_ORDER
    else:
        column, allowed = "group", C.GROUP_ORDER
    present = [value for value in allowed if (frame[column] == value).any()]
    groups = request.groups or present
    invalid = sorted(set(groups) - set(allowed))
    if invalid:
        raise ApiError(
            "invalid_report_group",
            "Unsupported descriptive comparison group.",
            status_code=400,
            details={"invalid": invalid, "allowed": list(allowed)},
        )
    stats = [
        _anova_stats(group, frame.loc[frame[column] == group, spec.column]) for group in groups
    ]
    return ensure_json_safe(
        {
            "metric": spec.name,
            "unit": spec.unit,
            "aggregation": spec.aggregation,
            "group_by": request.group_by,
            "from": resolved_from,
            "to": resolved_to,
            "groups": stats,
            "note": "descriptive_statistics_only",
            "quality": {
                "sample_count": sum(int(item["count"]) for item in stats),
                "group_count": len(stats),
            },
            "coverage": _coverage(frame, spec.column),
            "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
            "missing_reason": (None if any(int(item["count"]) for item in stats) else "no_data"),
        }
    )


def anova(config: Config, request: AnovaRequest) -> dict[str, Any]:
    """One-version compatibility alias for descriptive group comparison."""

    return group_comparison(config, request)


# Only metrics that sum. Filling a week the athlete did not train in with zero is
# a fact for a total — that week's distance really was zero — and an invention
# for an average, where it would drag a mean pace toward nothing. The chart needs
# the empty weeks, so only summable metrics are offered here.
VOLUME_METRICS: tuple[str, ...] = ("load", "distance", "duration")


def weekly_volume(
    config: Config,
    *,
    weeks_back: int,
    as_of: date,
    week_start: weeks.WeekStart | None = None,
) -> dict[str, Any]:
    """Per-week totals for the last ``weeks_back`` weeks, split by sport group.

    All three volume metrics in one response, on purpose. They come from the same
    rows, they cost one pass to compute together, and the reader switching from
    load to distance is asking the same question in different units — a round
    trip per unit would make an instant comparison feel like a page change. The
    sport split is here for the same reason.

    Every week in the window is returned, including the ones with no training: an
    empty week is a zero the athlete can see, not a gap in the chart.
    """
    resolved_week_start = week_start or db.load_week_start(config)
    specs = [METRIC_REGISTRY[name] for name in VOLUME_METRICS]
    starts = weeks.week_starts(as_of, weeks_back, resolved_week_start)
    window_from, window_to = starts[0], starts[-1] + timedelta(days=6)
    frame = _report_frame(config)
    if not frame.empty:
        frame = frame[
            frame["local_date"].notna()
            & (frame["local_date"] >= window_from)
            & (frame["local_date"] <= window_to)
        ]

    sums: dict[tuple[str, str], dict[str, float]] = {}
    counts: dict[tuple[str, str], int] = {}
    if not frame.empty:
        keyed = frame.copy()
        keyed["_week"] = keyed["local_date"].map(
            lambda value: weeks.week_key(value, resolved_week_start)
        )
        for (week_key, group), rows in keyed.groupby(["_week", "group"], sort=False):
            cell = (str(week_key), str(group))
            counts[cell] = int(len(rows))
            sums[cell] = {
                spec.name: float(
                    pd.to_numeric(rows[spec.column], errors="coerce").sum()
                )
                for spec in specs
            }

    current_week = weeks.week_key(as_of, resolved_week_start)
    points: list[dict[str, Any]] = []
    for start in starts:
        key = start.isoformat()
        present_groups = [
            group for group in C.GROUP_ORDER if (key, group) in sums
        ]
        points.append(
            {
                "bucket": key,
                "start": start,
                "end": start + timedelta(days=6),
                # The week in progress is shorter than the others by definition;
                # without saying so its lower bar reads as a drop in training.
                "partial": key == current_week,
                "count": sum(counts[(key, group)] for group in present_groups),
                "totals": {
                    spec.name: sum(
                        sums[(key, group)][spec.name] for group in present_groups
                    )
                    for spec in specs
                },
                "by_group": {group: sums[(key, group)] for group in present_groups},
                "count_by_group": {
                    group: counts[(key, group)] for group in present_groups
                },
            }
        )
    # Only groups this athlete actually trained in the window: a legend entry
    # that is empty in every week is noise on someone who does one sport.
    present = {group for _, group in sums}
    groups = [group for group in C.GROUP_ORDER if group in present]
    sample_count = int(sum(point["count"] for point in points))
    return ensure_json_safe(
        {
            "weeks": len(points),
            "week_start": resolved_week_start,
            "from": window_from,
            "to": window_to,
            "metrics": [
                {"name": spec.name, "unit": spec.unit, "aggregation": spec.aggregation}
                for spec in specs
            ],
            "groups": groups,
            "points": points,
            # Complete weeks only. A week two days old is short because it is
            # two days old, and including it tilted every slope downwards every
            # Monday — a trend that reports a decline on a schedule is measuring
            # the calendar, not the training.
            "trends": {
                spec.name: _trend(
                    [
                        {"bucket": point["bucket"], "value": point["totals"][spec.name]}
                        for point in points
                        if not point["partial"]
                    ],
                    bucket="week",
                    slope_unit="per_bucket",
                )
                for spec in specs
            },
            "quality": {
                "sample_count": sample_count,
                "bucket_count": len(points),
                "level": "sufficient" if sample_count else "insufficient",
            },
            # Per metric: distance is absent for a strength session, load for a
            # walk with no heart rate. One number could not say which.
            "coverage": {spec.name: _coverage(frame, spec.column) for spec in specs},
            "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
            "missing_reason": None if sample_count else "no_data",
        }
    )
