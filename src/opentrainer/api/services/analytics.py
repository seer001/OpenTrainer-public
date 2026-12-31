"""Analysis Core orchestration for typed React parity endpoints.

All calculations delegate to :mod:`opentrainer.analysis.metrics`.  This
module only resolves source frames, date windows, coverage and JSON-safe rows.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import asdict
from datetime import date, timedelta
from typing import Any, Literal, cast

import pandas as pd

from opentrainer.analysis import athlete, db, metrics
from opentrainer.analysis import constants as C
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.athlete import resolve_athlete_config
from opentrainer.config import Config


def _finite(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _positive(value: Any) -> float | None:
    number = _finite(value)
    return number if number is not None and number > 0 else None


def _as_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    return cast(date, pd.Timestamp(value).date())


def _validate_window(from_date: date, to_date: date) -> None:
    if from_date > to_date:
        raise ApiError(
            "invalid_date_range",
            "The from date must not be later than the to date.",
            status_code=400,
        )


def _filter_activities(
    activities: pd.DataFrame, from_date: date | None, to_date: date
) -> pd.DataFrame:
    if activities.empty:
        return activities.copy()
    dates = pd.to_datetime(activities["local_date"], errors="coerce").dt.date
    mask = dates.notna() & dates.le(to_date)
    if from_date is not None:
        mask &= dates.ge(from_date)
    return activities.loc[mask].copy()


def _latest_threshold(lt: pd.DataFrame, sports: frozenset[str]) -> float | None:
    if lt.empty or "lthr_bpm" not in lt:
        return None
    values = lt.loc[lt["sport"].isin(sports), "lthr_bpm"].dropna()
    return _finite(values.iloc[-1]) if not values.empty else None


def _core_inputs(
    config: Config, as_of: date
) -> tuple[
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
    athlete.AthleteProfile,
    pd.Series,
    pd.DataFrame,
]:
    activities = _filter_activities(db.load_activities(config), None, as_of)
    wellness = db.load_wellness(config)
    if not wellness.empty:
        wellness = wellness[wellness["date"] <= as_of]
    lt = db.load_lt_estimates(config)
    if not lt.empty:
        lt = lt[lt["date"] <= as_of]
    profile = athlete.resolve_profile(
        activities,
        wellness,
        resolve_athlete_config(config),
        today=as_of,
        lthr_bpm=_latest_threshold(lt, C.RUN_SPORTS),
        cycling_lthr_bpm=_latest_threshold(lt, C.CYCLE_SPORTS),
    )
    rest_hr = athlete.derive_resting_hr_series(wellness)
    trimp = metrics.trimp_per_activity(
        activities,
        rest_hr,
        profile.max_hr,
        profile.gender,
    )
    return activities, wellness, lt, profile, rest_hr, trimp


def _coverage(
    sample_count: int,
    expected_count: int,
    *,
    empty_reason: str,
    partial_reason: str,
) -> dict[str, Any]:
    if expected_count <= 0:
        return {
            "state": "missing",
            "ratio": None,
            "sample_count": 0,
            "expected_count": 0,
            "reason": empty_reason,
        }
    ratio = min(max(sample_count / expected_count, 0.0), 1.0)
    return {
        "state": "current" if sample_count == expected_count else "partial",
        "ratio": ratio,
        "sample_count": sample_count,
        "expected_count": expected_count,
        "reason": None if sample_count == expected_count else partial_reason,
    }


def _metric_coverage(
    metric: str,
    unit: str,
    sample_count: int,
    expected_count: int,
    *,
    no_eligible_reason: str,
    no_samples_reason: str,
    partial_reason: str,
) -> dict[str, Any]:
    if expected_count <= 0:
        return {
            "metric": metric,
            "unit": unit,
            "state": "missing",
            "ratio": None,
            "sample_count": 0,
            "expected_count": 0,
            "reason": no_eligible_reason,
        }
    ratio = min(max(sample_count / expected_count, 0.0), 1.0)
    if sample_count <= 0:
        state = "missing"
        reason = no_samples_reason
    elif sample_count < expected_count:
        state = "partial"
        reason = partial_reason
    else:
        state = "current"
        reason = None
    return {
        "metric": metric,
        "unit": unit,
        "state": state,
        "ratio": ratio,
        "sample_count": sample_count,
        "expected_count": expected_count,
        "reason": reason,
    }


def performance_load(
    config: Config,
    *,
    days: int,
    as_of: date,
) -> dict[str, Any]:
    start = as_of - timedelta(days=days - 1)
    activities, _wellness, _lt, _profile, rest_hr, trimp = _core_inputs(config, as_of)
    daily = metrics.daily_trimp_series(trimp, end=as_of)
    load = metrics.training_load_series(daily)
    monotony = metrics.monotony_strain(daily)
    ac = metrics.ac_ratio(load)

    points: list[dict[str, Any]] = []
    for index, row in load.loc[load.index.date >= start].iterrows():
        mono = monotony.loc[index] if index in monotony.index else None
        points.append(
            {
                "date": index.date(),
                "trimp": max(float(row["trimp"]), 0.0),
                "ctl": max(float(row["ctl"]), 0.0),
                "atl": max(float(row["atl"]), 0.0),
                "tsb": float(row["tsb"]),
                "ac_ratio": _finite(ac.get(index)),
                "monotony": _finite(mono["monotony"]) if mono is not None else None,
                "strain": _finite(mono["strain"]) if mono is not None else None,
            }
        )

    sport_ctl: list[dict[str, Any]] = []
    grouped = metrics.group_ctl(activities, trimp, as_of=as_of)
    if not grouped.empty:
        for index, row in grouped.loc[grouped.index.date >= start].iterrows():
            for group in grouped.columns:
                value = _finite(row[group])
                if value is not None:
                    sport_ctl.append(
                        {"date": index.date(), "group": str(group), "ctl": max(value, 0.0)}
                    )

    window_activities = _filter_activities(activities, start, as_of)
    window_ids = set(int(value) for value in window_activities["activity_id"].tolist())
    window_trimp = trimp[trimp["activity_id"].isin(window_ids)]
    relative_rows: list[dict[str, Any]] = []
    relative = metrics.relative_trimp(window_trimp, window_activities)
    if not relative.empty:
        for row in relative.itertuples(index=False):
            relative_value = _finite(row.rel_trimp)
            hours = _finite(row.hours)
            trimp_value = _finite(row.trimp)
            if relative_value is None or hours is None or trimp_value is None:
                continue
            relative_rows.append(
                {
                    "activity_id": int(row.activity_id),
                    "trimp": max(trimp_value, 0.0),
                    "hours": max(hours, 0.0),
                    "relative_trimp": max(relative_value, 0.0),
                }
            )

    valid_activities = window_activities[
        (pd.to_numeric(window_activities["duration_s"], errors="coerce") > 0)
        & pd.to_numeric(window_activities["avg_hr"], errors="coerce").notna()
    ]
    covered = (
        valid_activities["local_date"].map(rest_hr).notna().sum()
        if not valid_activities.empty
        else 0
    )
    coverage = _coverage(
        int(covered),
        int(len(valid_activities)),
        empty_reason="no_heart_rate_activities",
        partial_reason="resting_hr_coverage_incomplete",
    )
    latest = None
    if points:
        last = points[-1]
        ctl = float(last["ctl"])
        atl = float(last["atl"])
        latest = {
            "ctl": ctl,
            "atl": atl,
            "tsb": float(last["tsb"]),
            "ac_ratio": last["ac_ratio"],
            "workload_band": metrics.ac_workload_band(last["ac_ratio"]),
            "easy_trimp": _finite(metrics.easy_trimp(atl, ctl)),
        }
    return cast(
        dict[str, Any],
        ensure_json_safe(
            {
                "from": start,
                "to": as_of,
                "as_of": as_of,
                "days": days,
                "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
                "coverage": coverage,
                "missing_reason": coverage["reason"] if coverage["state"] == "missing" else None,
                "latest": latest,
                "points": points,
                "sport_ctl": sport_ctl,
                "relative_trimp": relative_rows,
            }
        ),
    )


def _pb_seconds(runs: pd.DataFrame) -> dict[str, float]:
    records = metrics.pbs_by_distance(runs)
    if records.empty:
        return {}
    return {
        str(row.distance_key): float(row.best_duration_s) for row in records.itertuples(index=False)
    }


def performance_fitness(
    config: Config,
    *,
    days: int,
    as_of: date,
) -> dict[str, Any]:
    start = as_of - timedelta(days=days - 1)
    activities, _wellness, _lt, profile, rest_hr, _trimp = _core_inputs(config, as_of)
    runs = activities[activities["sport"].isin(C.RUN_SPORTS)].copy()
    pace_runs = runs[runs["sport"].isin(C.PACE_SPORTS)].copy()
    window_runs = _filter_activities(runs, start, as_of)
    window_pace_runs = _filter_activities(pace_runs, start, as_of)
    preferences = db.load_analysis_preferences(config)
    per_run = metrics.effective_vo2max(
        runs,
        profile.max_hr,
        rest_hr,
        correction_factor=preferences.vo2max_correction_factor,
        gap_col="grade_adjusted_pace_s_per_km",
    )
    shape = metrics.effective_vo2max_shape(
        runs,
        profile.max_hr,
        rest_hr,
        as_of=as_of,
        correction_factor=preferences.vo2max_correction_factor,
        gap_col="grade_adjusted_pace_s_per_km",
    )
    marathon = metrics.marathon_shape(
        runs,
        as_of,
        mileage_window_weeks=preferences.marathon_mileage_weeks,
        long_run_window_weeks=preferences.marathon_long_run_weeks,
        mileage_weight=preferences.marathon_mileage_weight,
    )

    effective_points = [
        {
            "activity_id": int(row.activity_id),
            "date": _as_date(row.local_date),
            "vo2max": float(row.vo2max),
        }
        for row in per_run.itertuples(index=False)
        if _as_date(row.local_date) >= start and _finite(row.vo2max) is not None
    ]

    training_status = db.load_training_status(config)
    native_points: list[dict[str, Any]] = []
    if not training_status.empty:
        window = training_status[
            (training_status["date"] >= start) & (training_status["date"] <= as_of)
        ]
        for row in window.itertuples(index=False):
            running = _finite(row.vo2max_running)
            cycling = _finite(row.vo2max_cycling)
            if running is not None or cycling is not None:
                native_points.append({"date": row.date, "running": running, "cycling": cycling})

    pb_seconds = _pb_seconds(window_pace_runs)
    # Training paces are a prescription, not a window statistic. Deriving VDOT
    # only from standard-distance bests inside the window meant that an athlete
    # who had not raced in 90 days got no paces at all — the panel read
    # "資料不足" while the same request returned a perfectly good effective
    # VO2max. A race is the better basis when there is one; otherwise Daniels
    # treats effective VO2max as VDOT, and the response says which was used so
    # the reader knows how much to trust the numbers.
    vdot_basis: str | None = None
    vdot = None
    if pb_seconds:
        vdot = max(
            metrics.vdot_from_race(C.DISTANCE_BY_KEY[key].meters, seconds)
            for key, seconds in pb_seconds.items()
        )
        vdot_basis = "race_bests"
    else:
        shape_vo2 = _finite(getattr(shape, "shape", None))
        if shape_vo2 is not None and shape_vo2 > 0:
            vdot = metrics.vdot_from_vo2max(shape_vo2)
            vdot_basis = "effective_vo2max"
    daniels = (
        [
            {"zone": zone, "seconds_per_km": float(seconds)}
            for zone, seconds in metrics.daniels_paces(vdot).items()
            if _finite(seconds) is not None
        ]
        if vdot is not None
        else []
    )
    progression: list[dict[str, Any]] = []
    for distance_key in pb_seconds:
        rows = metrics.pb_progression(window_pace_runs, distance_key)
        for row in rows.itertuples(index=False):
            progression.append(
                {
                    "distance_key": distance_key,
                    "date": _as_date(row.local_date),
                    "duration_s": float(row.duration_s),
                    "is_new_pb": bool(row.is_new_pb),
                }
            )

    window_run_ids = set(int(value) for value in window_runs["activity_id"].tolist())
    covered_run_count = int(per_run["activity_id"].isin(window_run_ids).sum())
    expected = int(len(window_runs))
    coverage = _coverage(
        covered_run_count,
        expected,
        empty_reason="no_running_activities",
        partial_reason="pace_or_heart_rate_inputs_incomplete",
    )
    shape_dict = asdict(shape)
    shape_dict.pop("excluded_activity_ids", None)
    marathon_dict = asdict(marathon)
    return cast(
        dict[str, Any],
        ensure_json_safe(
            {
                "from": start,
                "to": as_of,
                "as_of": as_of,
                "days": days,
                "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
                "coverage": coverage,
                "missing_reason": coverage["reason"] if coverage["state"] == "missing" else None,
                "effective_vo2": shape_dict,
                "effective_vo2_points": effective_points,
                "native_vo2_points": native_points,
                "marathon_shape": marathon_dict,
                "vdot": vdot,
                "vdot_basis": vdot_basis,
                "daniels_paces": daniels,
                "pb_progression": progression,
            }
        ),
    )


_RUNNING_FORM_METRICS: tuple[tuple[str, str, str], ...] = (
    ("cadence", "avg_cadence_spm", "spm"),
    ("stride_length", "avg_stride_length_m", "m"),
    ("vertical_oscillation", "avg_vertical_oscillation_cm", "cm"),
    ("vertical_ratio", "avg_vertical_ratio_pct", "%"),
    ("ground_contact_time", "avg_ground_contact_time_ms", "ms"),
    ("ground_contact_balance", "avg_gct_balance_pct", "%"),
    ("running_power", "avg_running_power_w", "W"),
    ("grade_adjusted_pace", "grade_adjusted_pace_s_per_km", "s/km"),
)


def performance_running_form(
    config: Config,
    *,
    days: int,
    as_of: date,
) -> dict[str, Any]:
    """Return running dynamics, with smoothing owned by Python Analysis Core."""
    start = as_of - timedelta(days=days - 1)
    activities = _filter_activities(db.load_activities(config), start, as_of)
    runs = activities[activities["sport"].isin(C.RUN_SPORTS)].copy()
    trend = metrics.running_form_trends(runs, rolling_window=10)
    expected = int(len(runs))
    points: list[dict[str, Any]] = []
    component_coverage: list[dict[str, Any]] = []
    covered_activity_ids: set[int] = set()

    for metric_key, column, unit in _RUNNING_FORM_METRICS:
        numeric = pd.to_numeric(runs[column], errors="coerce")
        sample_count = int((numeric > 0).sum())
        component_coverage.append(
            _metric_coverage(
                metric_key,
                unit,
                sample_count,
                expected,
                no_eligible_reason="no_running_activities",
                no_samples_reason=f"{metric_key}_not_provided",
                partial_reason=f"{metric_key}_coverage_incomplete",
            )
        )
        for row in trend.itertuples(index=False):
            raw_value = _finite(getattr(row, column))
            rolling_value = _finite(getattr(row, f"{column}_rolling"))
            if raw_value is None or raw_value <= 0 or rolling_value is None:
                continue
            activity_id = int(row.activity_id)
            covered_activity_ids.add(activity_id)
            points.append(
                {
                    "activity_id": activity_id,
                    "date": _as_date(row.local_date),
                    "sport": str(row.sport),
                    "metric": metric_key,
                    "value": raw_value,
                    "rolling_10": rolling_value,
                    "unit": unit,
                }
            )

    covered = len(covered_activity_ids)
    coverage: dict[str, Any]
    if expected <= 0:
        coverage = {
            "state": "missing",
            "ratio": None,
            "sample_count": 0,
            "expected_count": 0,
            "reason": "no_running_activities",
        }
    elif covered <= 0:
        coverage = {
            "state": "missing",
            "ratio": 0.0,
            "sample_count": 0,
            "expected_count": expected,
            "reason": "running_dynamics_not_provided",
        }
    else:
        coverage = {
            "state": "current" if covered == expected else "partial",
            "ratio": covered / expected,
            "sample_count": covered,
            "expected_count": expected,
            "reason": None if covered == expected else "running_dynamics_coverage_incomplete",
        }
    source_date = max((point["date"] for point in points), default=None)
    return cast(
        dict[str, Any],
        ensure_json_safe(
            {
                "from": start,
                "to": as_of,
                "as_of": as_of,
                "days": days,
                "algorithm_version": C.RUNNING_FORM_ALGORITHM_VERSION,
                "coverage": coverage,
                "metric_coverage": component_coverage,
                "missing_reason": coverage["reason"] if coverage["state"] == "missing" else None,
                "provenance": {
                    "source_owner": "Garmin activity summary",
                    "formula_owner": "opentrainer.analysis.metrics.running_form_trends",
                    "method": "last_10_valid_observations_arithmetic_mean",
                    "sources": ["activities"],
                    "source_date": source_date,
                    "quality": coverage["state"],
                },
                "points": points,
            }
        ),
    )


def _latest_non_null(frame: pd.DataFrame, column: str) -> float | None:
    if frame.empty or column not in frame:
        return None
    values = pd.to_numeric(frame[column], errors="coerce").dropna()
    return _finite(values.iloc[-1]) if not values.empty else None


def performance_thresholds(
    config: Config,
    *,
    days: int,
    as_of: date,
) -> dict[str, Any]:
    """Expose Garmin and DFA threshold estimates without mixing sport ownership."""
    start = as_of - timedelta(days=days - 1)
    estimates = db.load_lt_estimates(config)
    if not estimates.empty:
        estimates = estimates[
            (estimates["date"] >= start)
            & (estimates["date"] <= as_of)
            & estimates["method"].isin(("garmin", "dfa_a1"))
        ].copy()
    garmin = estimates[estimates["method"] == "garmin"] if not estimates.empty else estimates
    run_garmin = garmin[garmin["sport"].isin(C.RUN_SPORTS)] if not garmin.empty else garmin
    cycle_garmin = garmin[garmin["sport"].isin(C.CYCLE_SPORTS)] if not garmin.empty else garmin
    dfa = estimates[estimates["method"] == "dfa_a1"] if not estimates.empty else estimates
    dfa_ok = dfa[dfa["quality"] == "ok"] if not dfa.empty else dfa
    positive_value_columns = (
        "lthr_bpm",
        "lt_pace_s_per_km",
        "lt_power_w",
        "hrvt1_bpm",
        "hrvt1_pace_s_per_km",
        "hrvt2_bpm",
        "hrvt2_pace_s_per_km",
    )
    nonnegative_value_columns = (
        "alpha1_mean",
        "artifact_pct",
    )
    points: list[dict[str, Any]] = []
    usable_rows = 0
    for row in estimates.itertuples(index=False):
        values = {column: _positive(getattr(row, column)) for column in positive_value_columns} | {
            column: (
                max(value, 0.0) if (value := _finite(getattr(row, column))) is not None else None
            )
            for column in nonnegative_value_columns
        }
        if any(value is not None for value in values.values()):
            usable_rows += 1
        points.append(
            {
                "date": _as_date(row.date),
                "activity_id": int(row.activity_id) if pd.notna(row.activity_id) else None,
                "method": str(row.method),
                "sport": str(row.sport) if pd.notna(row.sport) else None,
                **values,
                "quality": str(row.quality) if pd.notna(row.quality) else None,
            }
        )

    expected = int(len(estimates))
    coverage: dict[str, Any]
    if expected <= 0:
        coverage = {
            "state": "missing",
            "ratio": None,
            "sample_count": 0,
            "expected_count": 0,
            "reason": "no_threshold_estimates",
        }
    elif usable_rows <= 0:
        coverage = {
            "state": "missing",
            "ratio": 0.0,
            "sample_count": 0,
            "expected_count": expected,
            "reason": "threshold_values_not_provided",
        }
    else:
        coverage = {
            "state": "current" if usable_rows == expected else "partial",
            "ratio": usable_rows / expected,
            "sample_count": usable_rows,
            "expected_count": expected,
            "reason": None if usable_rows == expected else "threshold_coverage_incomplete",
        }
    component_coverage = [
        _metric_coverage(
            "running_lthr",
            "bpm",
            int(run_garmin["lthr_bpm"].notna().sum()) if not run_garmin.empty else 0,
            int(len(run_garmin)),
            no_eligible_reason="no_garmin_running_estimates",
            no_samples_reason="running_lthr_not_provided",
            partial_reason="running_lthr_coverage_incomplete",
        ),
        _metric_coverage(
            "running_lt_pace",
            "s/km",
            int(run_garmin["lt_pace_s_per_km"].notna().sum()) if not run_garmin.empty else 0,
            int(len(run_garmin)),
            no_eligible_reason="no_garmin_running_estimates",
            no_samples_reason="running_lt_pace_not_provided",
            partial_reason="running_lt_pace_coverage_incomplete",
        ),
        _metric_coverage(
            "running_lt_power",
            "W",
            int(run_garmin["lt_power_w"].notna().sum()) if not run_garmin.empty else 0,
            int(len(run_garmin)),
            no_eligible_reason="no_garmin_running_estimates",
            no_samples_reason="running_lt_power_not_provided",
            partial_reason="running_lt_power_coverage_incomplete",
        ),
        _metric_coverage(
            "dfa_hrvt",
            "bpm",
            int(dfa_ok[["hrvt1_bpm", "hrvt2_bpm"]].notna().any(axis=1).sum())
            if not dfa_ok.empty
            else 0,
            int(len(dfa)),
            no_eligible_reason="dfa_not_available",
            no_samples_reason="dfa_quality_not_usable",
            partial_reason="dfa_quality_coverage_incomplete",
        ),
    ]
    garmin_source_date = max(garmin["date"], default=None) if not garmin.empty else None
    dfa_source_date = max(dfa["date"], default=None) if not dfa.empty else None
    return cast(
        dict[str, Any],
        ensure_json_safe(
            {
                "from": start,
                "to": as_of,
                "as_of": as_of,
                "days": days,
                "algorithm_version": C.THRESHOLDS_ALGORITHM_VERSION,
                "coverage": coverage,
                "metric_coverage": component_coverage,
                "missing_reason": coverage["reason"] if coverage["state"] == "missing" else None,
                "provenance": [
                    {
                        "source_owner": "Garmin lactate threshold",
                        "formula_owner": "opentrainer.parsers.lactate_threshold",
                        "method": "garmin",
                        "sources": ["lt_estimates"],
                        "source_date": garmin_source_date,
                        "quality": "source_reported",
                    },
                    {
                        "source_owner": "Recorded R-R intervals",
                        "formula_owner": "opentrainer.analysis.dfa",
                        "method": "dfa_a1",
                        "sources": ["activity_rr", "lt_estimates"],
                        "source_date": dfa_source_date,
                        "quality": (
                            "ok"
                            if not dfa_ok.empty
                            else "not_provided"
                            if dfa.empty
                            else "insufficient"
                        ),
                    },
                ],
                "latest": {
                    "running_lthr_bpm": _latest_non_null(run_garmin, "lthr_bpm"),
                    "running_lt_pace_s_per_km": _latest_non_null(run_garmin, "lt_pace_s_per_km"),
                    "running_lt_power_w": _latest_non_null(run_garmin, "lt_power_w"),
                    "cycling_lthr_bpm": _latest_non_null(cycle_garmin, "lthr_bpm"),
                    "dfa_hrvt1_bpm": _latest_non_null(dfa_ok, "hrvt1_bpm"),
                    "dfa_hrvt2_bpm": _latest_non_null(dfa_ok, "hrvt2_bpm"),
                },
                "points": points,
            }
        ),
    )


def _cycling_ftp(
    estimates: pd.DataFrame,
) -> tuple[float | None, dict[str, Any]]:
    """Apply the legacy cycling-page FTP precedence with auditable source data."""
    hr_rows = estimates[(estimates["method"] == "hr_deflection") & estimates["lt_power_w"].notna()]
    if not hr_rows.empty:
        row = hr_rows.iloc[-1]
        return _positive(row["lt_power_w"]), {
            "method": "hr_deflection",
            "source_date": _as_date(row["date"]),
            "activity_id": (int(row["activity_id"]) if pd.notna(row["activity_id"]) else None),
            "quality": str(row["quality"]) if pd.notna(row["quality"]) else None,
            "rolling_window_days": None,
        }

    friel = estimates[(estimates["method"] == "friel_tt") & estimates["lt_power_w"].notna()]
    trend = metrics.cycling_ftp_trend(friel, 42)
    if trend.empty:
        return None, {
            "method": "none",
            "source_date": None,
            "activity_id": None,
            "quality": None,
            "rolling_window_days": None,
        }
    value = _positive(trend.iloc[-1])
    end = trend.index[-1].date()
    start = end - timedelta(days=41)
    candidates = friel[(friel["date"] >= start) & (friel["date"] <= end)]
    source = candidates.loc[pd.to_numeric(candidates["lt_power_w"], errors="coerce").idxmax()]
    return value, {
        "method": "friel_tt_rolling_max",
        "source_date": _as_date(source["date"]),
        "activity_id": (int(source["activity_id"]) if pd.notna(source["activity_id"]) else None),
        "quality": str(source["quality"]) if pd.notna(source["quality"]) else None,
        "rolling_window_days": 42,
    }


def performance_cycling(
    config: Config,
    *,
    days: int,
    as_of: date,
) -> dict[str, Any]:
    """Return cycling FTP, load, zones and volume from Analysis Core formulas."""
    start = as_of - timedelta(days=days - 1)
    activities = _filter_activities(db.load_activities(config), start, as_of)
    rides = activities[activities["sport"].isin(C.CYCLE_SPORTS)].copy()
    estimates = db.load_lt_estimates(config)
    if not estimates.empty:
        estimates = estimates[
            (estimates["date"] >= start)
            & (estimates["date"] <= as_of)
            & estimates["sport"].isin(C.CYCLE_SPORTS)
        ].copy()
    latest_ftp, ftp_provenance = _cycling_ftp(estimates)
    ftp_rows = estimates[
        estimates["method"].isin(("hr_deflection", "friel_tt")) & estimates["lt_power_w"].notna()
    ]
    ftp_points = [
        {
            "date": _as_date(row.date),
            "activity_id": int(row.activity_id) if pd.notna(row.activity_id) else None,
            "method": str(row.method),
            "ftp_w": float(row.lt_power_w),
            "quality": str(row.quality) if pd.notna(row.quality) else None,
        }
        for row in ftp_rows.itertuples(index=False)
        if _finite(row.lt_power_w) is not None and float(row.lt_power_w) > 0
    ]

    weekly = metrics.tss_weekly(rides)
    weekly_rows = [
        {
            "week_end": index.date(),
            "tss": max(float(row["tss"]), 0.0),
            "if_mean": (
                max(value, 0.0) if (value := _finite(row["if_mean"])) is not None else None
            ),
            "rides": int(row["rides"]),
            "tss_coverage": min(max(float(row["tss_coverage"]), 0.0), 1.0),
        }
        for index, row in weekly.iterrows()
    ]

    zones = db.load_all_hr_zones(config)
    if not zones.empty:
        zones = zones[
            (zones["local_date"] >= start)
            & (zones["local_date"] <= as_of)
            & zones["sport"].isin(C.CYCLE_SPORTS)
        ].copy()
    zone_weekly = metrics.zone_time_weekly(zones, sports=C.CYCLE_SPORTS)
    zone_rows = [
        {
            "week_end": index.date(),
            "zone_index": int(zone),
            "hours": max(float(row[zone]), 0.0),
        }
        for index, row in zone_weekly.iterrows()
        for zone in zone_weekly.columns
        if _finite(row[zone]) is not None
    ]

    volume = metrics.aggregate_mileage(
        rides, freq="W", moving_avg=4, week_start=db.load_week_start(config)
    )
    volume_rows = [
        {
            "week_end": index.date(),
            "distance_km": max(float(row["distance_km"]), 0.0),
            "moving_time_h": max(float(row["moving_time_h"]), 0.0),
            "ride_count": int(row["count"]),
            "moving_average_distance_km": max(float(row["ma_distance_km"]), 0.0),
            "moving_average_time_h": max(float(row["ma_moving_time_h"]), 0.0),
        }
        for index, row in volume.iterrows()
    ]

    ride_count = int(len(rides))
    tss_count = int(rides["tss"].notna().sum()) if not rides.empty else 0
    zoned_count = (
        int(zones.loc[pd.to_numeric(zones["time_s"], errors="coerce") > 0, "activity_id"].nunique())
        if not zones.empty
        else 0
    )
    duration_count = (
        int((pd.to_numeric(rides["duration_s"], errors="coerce") > 0).sum())
        if not rides.empty
        else 0
    )
    coverage: dict[str, Any]
    if ride_count <= 0:
        coverage = {
            "state": "missing",
            "ratio": None,
            "sample_count": 0,
            "expected_count": 0,
            "reason": "no_cycling_activities",
        }
    else:
        coverage = {
            "state": "current" if tss_count == ride_count else "partial",
            "ratio": tss_count / ride_count,
            "sample_count": tss_count,
            "expected_count": ride_count,
            "reason": (None if tss_count == ride_count else "cycling_tss_coverage_incomplete"),
        }
    component_coverage = [
        _metric_coverage(
            "tss_if",
            "TSS",
            tss_count,
            ride_count,
            no_eligible_reason="no_cycling_activities",
            no_samples_reason="cycling_tss_not_provided",
            partial_reason="cycling_tss_coverage_incomplete",
        ),
        _metric_coverage(
            "hr_zones",
            "h",
            zoned_count,
            ride_count,
            no_eligible_reason="no_cycling_activities",
            no_samples_reason="cycling_zones_not_provided",
            partial_reason="cycling_zone_coverage_incomplete",
        ),
        _metric_coverage(
            "ftp",
            "W",
            1 if latest_ftp is not None else 0,
            1 if ride_count > 0 else 0,
            no_eligible_reason="no_cycling_activities",
            no_samples_reason="cycling_ftp_not_available",
            partial_reason="cycling_ftp_coverage_incomplete",
        ),
        _metric_coverage(
            "volume",
            "h",
            duration_count,
            ride_count,
            no_eligible_reason="no_cycling_activities",
            no_samples_reason="cycling_duration_not_provided",
            partial_reason="cycling_duration_coverage_incomplete",
        ),
    ]

    training_status = db.load_training_status(config)
    if not training_status.empty:
        training_status = training_status[
            (training_status["date"] >= start) & (training_status["date"] <= as_of)
        ]
    cycling_vo2max = _latest_non_null(training_status, "vo2max_cycling")
    latest_ride_date = (
        max((_as_date(value) for value in rides["local_date"]), default=None)
        if not rides.empty
        else None
    )
    latest_zone_date = (
        max((_as_date(value) for value in zones["local_date"]), default=None)
        if not zones.empty
        else None
    )
    return cast(
        dict[str, Any],
        ensure_json_safe(
            {
                "from": start,
                "to": as_of,
                "as_of": as_of,
                "days": days,
                "algorithm_version": C.CYCLING_ALGORITHM_VERSION,
                "coverage": coverage,
                "component_coverage": component_coverage,
                "missing_reason": coverage["reason"] if coverage["state"] == "missing" else None,
                "provenance": [
                    {
                        "source_owner": "Cycling threshold estimates",
                        "formula_owner": "opentrainer.analysis.metrics.cycling_ftp_trend",
                        "method": ftp_provenance["method"],
                        "sources": ["lt_estimates"],
                        "source_date": ftp_provenance["source_date"],
                        "quality": ftp_provenance["quality"],
                    },
                    {
                        "source_owner": "Garmin activity summary",
                        "formula_owner": "opentrainer.analysis.metrics.tss_weekly",
                        "method": "weekly_tss_and_mean_if",
                        "sources": ["activities"],
                        "source_date": latest_ride_date,
                        "quality": component_coverage[0]["state"],
                    },
                    {
                        "source_owner": "Garmin activity zones",
                        "formula_owner": "opentrainer.analysis.metrics.zone_time_weekly",
                        "method": "weekly_hr_zone_hours",
                        "sources": ["activity_zones", "activities"],
                        "source_date": latest_zone_date,
                        "quality": component_coverage[1]["state"],
                    },
                    {
                        "source_owner": "Garmin activity summary",
                        "formula_owner": "opentrainer.analysis.metrics.aggregate_mileage",
                        "method": "weekly_volume_with_4_week_mean",
                        "sources": ["activities"],
                        "source_date": latest_ride_date,
                        "quality": component_coverage[3]["state"],
                    },
                ],
                "rides_total": ride_count,
                "moving_time_h": max(float(rides["duration_s"].fillna(0).sum()) / 3600.0, 0.0),
                "distance_km": max(float(rides["distance_m"].fillna(0).sum()) / 1000.0, 0.0),
                "cycling_vo2max": cycling_vo2max,
                "latest_ftp_w": latest_ftp,
                "ftp_provenance": ftp_provenance,
                "ftp_points": ftp_points,
                "weekly_load": weekly_rows,
                "zones": zone_rows,
                "volume": volume_rows,
            }
        ),
    )


def weekly_report(
    config: Config,
    *,
    weeks: int,
    as_of: date,
) -> dict[str, Any]:
    start = as_of - timedelta(days=weeks * 7 - 1)
    activities, _wellness, _lt, profile, rest_hr, trimp = _core_inputs(config, as_of)
    week_start = db.load_week_start(config)
    weekly = metrics.weekly_summary(
        activities, trimp, as_of=as_of, week_start=week_start
    ).tail(weeks)
    daily_load = metrics.training_load_series(metrics.daily_trimp_series(trimp, end=as_of))
    latest_tsb = (
        _finite(daily_load["tsb"].iloc[-1])
        if not daily_load.empty
        else None
    )
    runs = activities[activities["sport"].isin(C.RUN_SPORTS)].copy()
    preferences = db.load_analysis_preferences(config)
    vo2_per_run = metrics.effective_vo2max(
        runs,
        profile.max_hr,
        rest_hr,
        correction_factor=preferences.vo2max_correction_factor,
        gap_col="grade_adjusted_pace_s_per_km",
    )
    vo2_trend = metrics.legacy_vo2max_trend(vo2_per_run, as_of=as_of)
    vo2_direction = metrics.vo2max_direction(vo2_trend)
    zones = db.load_all_hr_zones(config)
    if not zones.empty:
        zones = zones[zones["local_date"] <= as_of]
    zone_weekly = metrics.zone_time_weekly(zones, sports=C.RUN_SPORTS)
    split = metrics.intensity_split(zones, activities, sports=C.RUN_SPORTS)
    items: list[dict[str, Any]] = []
    for index, row in weekly.iterrows():
        zone_row = zone_weekly.loc[index] if index in zone_weekly.index else None
        split_row = split.loc[index] if index in split.index else None
        ramp_pct = _finite(row["ramp_pct"])
        items.append(
            {
                "week_end": index.date(),
                "distance_km": max(float(row["distance_km"]), 0.0),
                "moving_time_h": max(float(row["moving_time_h"]), 0.0),
                "activity_count": max(int(row["count"]), 0),
                "trimp": max(float(row["trimp"]), 0.0),
                "ramp_pct": ramp_pct,
                "ramp_flag": bool(row["ramp_flag"]),
                "zone_hours": (
                    {
                        str(int(zone)): max(float(zone_row[zone]), 0.0)
                        for zone in zone_weekly.columns
                        if _finite(zone_row[zone]) is not None
                    }
                    if zone_row is not None
                    else {}
                ),
                "easy_pct": _finite(split_row["easy_pct"]) if split_row is not None else None,
                "hard_pct": _finite(split_row["hard_pct"]) if split_row is not None else None,
                "zone_coverage": (
                    _finite(split_row["coverage"]) if split_row is not None else None
                ),
            }
        )
    window_activities = _filter_activities(activities, start, as_of)
    eligible = window_activities[
        (pd.to_numeric(window_activities["duration_s"], errors="coerce") > 0)
        & pd.to_numeric(window_activities["avg_hr"], errors="coerce").notna()
    ]
    covered = eligible["local_date"].map(rest_hr).notna().sum() if not eligible.empty else 0
    coverage = _coverage(
        int(covered),
        int(len(eligible)),
        empty_reason="no_activities_in_window",
        partial_reason="heart_rate_or_resting_hr_coverage_incomplete",
    )
    return cast(
        dict[str, Any],
        ensure_json_safe(
            {
                "from": start,
                "to": as_of,
                "weeks": weeks,
                "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
                "coverage": coverage,
                "missing_reason": coverage["reason"] if coverage["state"] == "missing" else None,
                "latest_tsb": latest_tsb,
                "vo2max_direction": vo2_direction,
                "items": items,
            }
        ),
    )


# Garmin sends `typeId` as a bare integer and leaves `prTypeLabelKey` null, so
# the meaning of each code has to be established from the records themselves.
# The entries below are deliberately limited to known Garmin record semantics.
# Unrecognised codes stay undecoded instead of receiving a plausible-looking
# label from their magnitude.
#
# Everything else stays undecoded on purpose. A record labelled "最長跑步
# 545 km" because the code was guessed is a worse outcome than one labelled as
# unnamed: the value is still shown, but nothing claims to know what it means.
_PR_TYPES: dict[int, tuple[str, str | None]] = {
    1: ("1 公里最快時間", "s"),
    2: ("1 英里最快時間", "s"),
    3: ("5 公里最快時間", "s"),
    4: ("10 公里最快時間", "s"),
    5: ("半程馬拉松最快時間", "s"),
    6: ("馬拉松最快時間", "s"),
    7: ("最長跑步距離", "m"),
    8: ("最長騎乘距離", "m"),
    10: ("20 分鐘最大平均功率", "W"),
}


def _personal_record_label(type_code: str, stored_unit: str | None) -> tuple[str, str | None]:
    """Name and unit for a Garmin personal-record type code.

    A stored unit always wins: if a future capture starts carrying one, that is
    better evidence than this table.
    """
    try:
        known = _PR_TYPES.get(int(type_code))
    except (TypeError, ValueError):
        known = None
    if known is None:
        return f"Garmin 紀錄 #{type_code}", stored_unit
    name, unit = known
    return name, stored_unit or unit


def _achievement_rows(config: Config, from_date: date, to_date: date) -> list[dict[str, Any]]:
    try:
        with db.connect(config) as conn:
            records = conn.execute(
                """
                SELECT type, value, unit, achieved_at
                FROM personal_records
                WHERE date(achieved_at) BETWEEN ? AND ?
                ORDER BY achieved_at DESC, id DESC
                """,
                (from_date.isoformat(), to_date.isoformat()),
            ).fetchall()
            badges = conn.execute(
                """
                SELECT garmin_badge_id, name, earned_at
                FROM badges
                WHERE date(earned_at) BETWEEN ? AND ?
                ORDER BY earned_at DESC, id DESC
                """,
                (from_date.isoformat(), to_date.isoformat()),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return []
    return [
        {
            "kind": "personal_record",
            "key": str(row[0]),
            "name": _personal_record_label(str(row[0]), row[2])[0],
            "value": _finite(row[1]),
            "unit": _personal_record_label(str(row[0]), row[2])[1],
            "achieved_at": row[3],
        }
        for row in records
    ] + [
        {
            "kind": "badge",
            "key": str(row[0]),
            "name": str(row[1]),
            "value": None,
            "unit": None,
            "achieved_at": row[2],
        }
        for row in badges
    ]


def statistics(
    config: Config,
    *,
    from_date: date,
    to_date: date,
    frequency: Literal["week", "month", "year"],
    volume_metric: Literal["distance", "time"],
) -> dict[str, Any]:
    _validate_window(from_date, to_date)
    activities = _filter_activities(db.load_activities(config), from_date, to_date)
    freq_code = {"week": "W", "month": "M", "year": "Y"}[frequency]
    mileage = metrics.aggregate_mileage(
        activities, freq=freq_code, moving_avg=4, week_start=db.load_week_start(config)
    )
    mileage_rows = [
        {
            "period_end": index.date(),
            "distance_km": max(float(row["distance_km"]), 0.0),
            "moving_time_h": max(float(row["moving_time_h"]), 0.0),
            "count": max(int(row["count"]), 0),
            "moving_average_distance_km": max(float(row["ma_distance_km"]), 0.0),
            "moving_average_time_h": max(float(row["ma_moving_time_h"]), 0.0),
        }
        for index, row in mileage.iterrows()
    ]

    pace_runs = activities[activities["sport"].isin(C.PACE_SPORTS)]
    records = [
        {
            "distance_key": str(row.distance_key),
            "label": str(row.label),
            "meters": float(row.meters),
            "duration_s": float(row.best_duration_s),
            "achieved_on": _as_date(row.achieved_on),
            "activity_id": int(row.activity_id),
        }
        for row in metrics.records_table(pace_runs).itertuples(index=False)
    ]

    def distributions(frame: pd.DataFrame, key: str) -> list[dict[str, Any]]:
        return [
            {
                "key": str(getattr(row, key)),
                "count": int(row.count),
                "distance_km": max(float(row.distance_km), 0.0),
                "moving_time_h": max(float(row.moving_time_h), 0.0),
                "share_pct": min(max(float(row.share_pct), 0.0), 100.0),
            }
            for row in frame.itertuples(index=False)
        ]

    climb_rows: list[dict[str, Any]] = []
    for group, sports in (("hike", C.HIKE_SPORTS), ("trail", C.TRAIL_SPORTS)):
        climbs = metrics.climb_metrics(activities, sports)
        if climbs.empty:
            continue
        climb_rows.append(
            {
                "group": group,
                "activity_count": int(len(climbs)),
                "elevation_gain_m": max(float(climbs["elevation_gain_m"].sum()), 0.0),
                "moving_time_h": max(float(climbs["duration_h"].sum()), 0.0),
                "median_ascent_rate_m_per_h": _finite(climbs["ascent_rate_m_per_h"].median()),
            }
        )
    streak = metrics.streaks(activities, to_date)
    metric_column = "duration_s" if volume_metric == "time" else "distance_m"
    # The raw metric columns are metres and seconds; every volume figure this
    # endpoint reports is km or hours (`mileage` and `seasons` both are), so the
    # calendar is scaled here too rather than leaving one series in base units
    # for the client to guess at.
    scale = 3600.0 if volume_metric == "time" else 1000.0
    calendar = metrics.calendar_matrix(activities, metric=metric_column, year=to_date.year)
    calendar_rows = [
        {
            "date": _as_date(row.date),
            "value": max(float(row.value), 0.0) / scale,
            "iso_week": int(row.iso_week),
            "weekday": int(row.weekday),
        }
        for row in calendar.itertuples(index=False)
    ]
    seasons = metrics.season_compare(activities, metric=metric_column, scale=scale)
    season_rows = [
        {
            "year": int(row.year),
            "day_of_year": int(row.day_of_year),
            "cumulative": max(float(row.cumulative), 0.0),
        }
        for row in seasons.itertuples(index=False)
    ]
    expected = int(len(activities))
    coverage = _coverage(
        expected,
        expected,
        empty_reason="no_activities_in_window",
        partial_reason="activity_coverage_incomplete",
    )
    return cast(
        dict[str, Any],
        ensure_json_safe(
            {
                "from": from_date,
                "to": to_date,
                "frequency": frequency,
                "volume_metric": volume_metric,
                "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
                "coverage": coverage,
                "missing_reason": coverage["reason"] if coverage["state"] == "missing" else None,
                "mileage": mileage_rows,
                "records": records,
                "sport_distribution": distributions(
                    metrics.sport_distribution(activities), "sport"
                ),
                "group_distribution": distributions(
                    metrics.group_distribution(activities), "group"
                ),
                "climbs": climb_rows,
                "streaks": asdict(streak),
                "calendar": calendar_rows,
                "seasons": season_rows,
                "achievements": _achievement_rows(config, from_date, to_date),
            }
        ),
    )
