"""Parse Garmin Connect API activity JSON into a row dict matching `activities` schema."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from math import isfinite
from pathlib import Path
from typing import Any

import fitparse

from opentrainer.sources.identity import normalise_identity

ACTIVITY_STREAMS_PARSER_VERSION = "2"

# Garmin's descriptor names do not share one unit. ``directRunCadence`` is
# strides/minute for running-family activities, while walking reports full
# steps/minute and cycling has its own revolutions/minute descriptor. Keep this
# source-boundary vocabulary local to the parser: Analysis Core sport groups
# are an analytical opinion and must not become a parser dependency.
GARMIN_STRIDE_CADENCE_SPORTS = frozenset(
    {"running", "trail_running", "track_running", "treadmill_running", "hiking"}
)
_WALKING_CADENCE_SPORTS = frozenset({"walking"})
_CYCLING_CADENCE_SPORTS = frozenset(
    {"cycling", "road_biking", "indoor_cycling", "virtual_ride"}
)


def _utc(iso_str: str | None) -> str | None:
    """Convert Garmin API timestamp string (no tz, assume UTC) to ISO with +00:00."""
    if not iso_str:
        return None
    s = iso_str.replace("Z", "")
    if "." in s:
        s = s.split(".", 1)[0]
    dt = datetime.fromisoformat(s).replace(tzinfo=UTC)
    return dt.isoformat()


def _summary(data: dict[str, Any]) -> dict[str, Any]:
    """Return the activity `summaryDTO` sub-dict, or {} if absent.

    Garmin Connect's `/activity/<id>` endpoint nests almost all metrics under
    `summaryDTO`. Older fixtures and the activities-list summary put fields at
    the top level, so callers must fall back from summary → top-level.
    """
    return data.get("summaryDTO") or {}


def _gap_speed_to_pace(speed_mps: Any) -> float | None:
    """Convert grade-adjusted speed (m/s) to pace (s/km).

    Garmin reports `avgGradeAdjustedSpeed` in m/s. The DB stores pace as s/km,
    matching how we surface run pace elsewhere. 0 m/s would produce a divide-
    by-zero, so guard for it.
    """
    if speed_mps in (None, 0, 0.0):
        return None
    try:
        return 1000.0 / float(speed_mps)
    except (TypeError, ValueError):
        return None


def _stride_cm_to_m(value: Any) -> float | None:
    """Garmin reports `strideLength` in cm; schema column is meters."""
    if value is None:
        return None
    try:
        return float(value) / 100.0
    except (TypeError, ValueError):
        return None


def _end_time(start_iso: str | None, elapsed_s: Any) -> str | None:
    """When the activity finished: start plus elapsed, not moving, time.

    Elapsed is the right span for an end timestamp — an activity that was
    paused still ended when it ended. The column had no source at all before
    this, so historical rows could not populate it.
    """
    if not start_iso or elapsed_s is None or isinstance(elapsed_s, bool):
        return None
    if not isinstance(elapsed_s, (int, float)) or elapsed_s < 0:
        return None
    try:
        started = datetime.fromisoformat(start_iso)
    except ValueError:
        return None
    return (started + timedelta(seconds=float(elapsed_s))).isoformat()


def _garmin_scale(value: Any, step: int, offset: int, ceiling: int) -> int | None:
    """Convert one of Garmin's 0-100 subjective scales to this schema's range.

    Connect stores RPE as {10, 20, … 100} and "feel" as {0, 25, 50, 75, 100} —
    a 1-10 and a 1-5 scale multiplied out. `offset` is what to add after
    dividing, so feel's 0 becomes 1 while RPE's 10 already is.

    A value that is not on the expected grid is dropped rather than rounded
    onto it. An unrecognised value is far more likely to mean the API changed
    than that Garmin added a gradation, and a wrong RPE is worse than none.
    """
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value % step != 0:
        return None
    scaled = int(value // step) + offset
    return scaled if 1 <= scaled <= ceiling else None


def parse_api_activity(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Garmin Connect activity payload into an `activities` row dict.

    Real `/activity/<id>` payloads nest metrics under `summaryDTO` and use
    `activityTypeDTO` / `eventTypeDTO` (not `activityType` / `eventType`). We
    still fall back to the older top-level shape so tests / hand-crafted
    minimal payloads keep working.
    """
    summary = _summary(data)
    sport = (
        (data.get("activityTypeDTO") or {}).get("typeKey")
        or (data.get("activityType") or {}).get("typeKey")
    )
    sub_sport = (
        (data.get("eventTypeDTO") or {}).get("typeKey")
        or (data.get("eventType") or {}).get("typeKey")
    )

    start_time_raw = (
        summary.get("startTimeGMT")
        or data.get("startTimeGMT")
    )

    # Allow either nesting; summary wins because that's where real payloads put
    # the value.
    def s(*keys: str) -> Any:
        for k in keys:
            v = summary.get(k)
            if v is not None:
                return v
        for k in keys:
            v = data.get(k)
            if v is not None:
                return v
        return None

    def s_first_positive(*keys: str) -> Any:
        """Like s(), but treats 0/0.0 as missing — Garmin reports
        movingDuration=0.0 for stationary indoor activities."""
        for k in keys:
            v = s(k)
            if v:
                return v
        return s(*keys)  # all zero/absent: keep legacy value (0.0 or None)

    is_running = sport == "running"
    is_cycling = sport == "cycling"

    avg_power = s("averagePower", "avgPower")
    norm_power = s("normalizedPower")
    weather_temp = s("averageTemperature", "weatherTemperature")
    if isinstance(weather_temp, dict):
        weather_temp = weather_temp.get("value")

    identity = normalise_identity("garmin", data.get("activityId"))
    row: dict[str, Any] = {
        "source": identity.source,
        "source_activity_id": identity.source_activity_id,
        "start_time": _utc(start_time_raw),
        "end_time": _end_time(_utc(start_time_raw), s("elapsedDuration")),
        "sport": sport,
        "sub_sport": sub_sport,
        "duration_s": s_first_positive("movingDuration", "duration", "elapsedDuration"),
        "distance_m": s("distance"),
        "calories": s("calories"),
        "elevation_gain_m": s("elevationGain"),
        "total_descent_m": s("elevationLoss"),
        "avg_hr": s("averageHR"),
        "max_hr": s("maxHR"),
        "min_hr": s("minHR"),

        # intensity / load
        "training_load_focus": s("trainingEffectLabel"),
        "training_effect_aerobic": s("trainingEffect"),
        "training_effect_anaerobic": s("anaerobicTrainingEffect"),
        "aerobic_te_label": s("aerobicTrainingEffectMessage"),
        "anaerobic_te_label": s("anaerobicTrainingEffectMessage"),
        # epoc / recoveryTime / performanceCondition / vO2MaxValue are NOT
        # returned by the `/activity/<id>` endpoint — they live elsewhere
        # (training status, FIT files). Leave None when absent.
        "epoc_ml_kg": s("epoc"),
        "exercise_load": s("activityTrainingLoad", "trainingLoad"),
        "recovery_time_h": s("recoveryTime"),
        "performance_condition": s("performanceCondition"),
        "vo2max_after": s("vO2MaxValue"),
        "body_battery_delta": s("differenceBodyBattery"),

        # running dynamics — real key is `averageRunCadence`, not
        # `averageRunningCadenceInStepsPerMinute`.
        "avg_cadence_spm": s(
            "averageRunCadence",
            "averageBikingCadenceInRevPerMinute",
            "averageRunningCadenceInStepsPerMinute",
        ),
        "max_cadence_spm": s(
            "maxRunCadence",
            "maxBikingCadenceInRevPerMinute",
            "maxRunningCadenceInStepsPerMinute",
        ),
        # strideLength is cm in the API but the schema column is meters.
        "avg_stride_length_m": _stride_cm_to_m(s("strideLength", "avgStrideLength")),
        "avg_vertical_oscillation_cm": s("verticalOscillation", "avgVerticalOscillation"),
        "avg_vertical_ratio_pct": s("verticalRatio", "avgVerticalRatio"),
        "avg_ground_contact_time_ms": s("groundContactTime", "avgGroundContactTime"),
        "avg_gct_balance_pct": s("groundContactBalance", "avgGroundContactBalance"),
        "avg_running_power_w": avg_power if is_running else None,
        "np_running_power_w": norm_power if is_running else None,
        # avgGradeAdjustedSpeed is m/s in the API; column is s/km.
        "grade_adjusted_pace_s_per_km": _gap_speed_to_pace(s("avgGradeAdjustedSpeed")),

        # cycling power
        "avg_power_w": avg_power if is_cycling else None,
        "np_power_w": norm_power if is_cycling else None,
        "intensity_factor": s("intensityFactor"),
        "tss": s("trainingStressScore"),

        # swim — not present in `/activity/<id>` for runs; will populate when
        # a swim activity syncs.
        "pool_length_m": s("poolLength"),
        "total_strokes": s("strokes"),
        "avg_swolf": s("avgSwolf"),
        "stroke_type": s("strokeType"),

        # strength
        "total_sets": s("totalSets"),
        "total_reps": s("totalReps"),

        # weather — `averageTemperature` is a scalar in real payloads
        "weather_temp_c": weather_temp,
        "weather_temp_max_c": s("maxTemperature"),
        "weather_temp_min_c": s("minTemperature"),

        # Present in every capture but previously discarded on the way in.
        "moving_duration_s": s("movingDuration"),
        "moderate_intensity_min": s("moderateIntensityMinutes"),
        "vigorous_intensity_min": s("vigorousIntensityMinutes"),
        "stamina_potential_begin_pct": s("beginPotentialStamina"),
        "stamina_potential_end_pct": s("endPotentialStamina"),
        "stamina_min_available_pct": s("minAvailableStamina"),
        "total_steps": s("steps"),
        "max_power_w": s("maxPower"),
        "min_power_w": s("minPower"),
        "total_work_kj": s("totalWork"),
        "sweat_loss_ml": s("waterEstimated"),

        # What the athlete told Garmin. Kept apart from `rpe`/`feeling`, which
        # hold what they told this application — see migration 027.
        "garmin_rpe": _garmin_scale(s("directWorkoutRpe"), 10, 0, 10),
        "garmin_feel": _garmin_scale(s("directWorkoutFeel"), 25, 1, 5),

        "raw_json": json.dumps(data, ensure_ascii=False),
    }
    return row


_FIT_SPORT_MAP = {
    "running": "running",
    "cycling": "cycling",
    "swimming": "swimming",
    "training": "strength_training",
    "hiking": "hiking",
    "walking": "walking",
}


def _fit_dt(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=UTC)
        return v.isoformat()
    return None


def _semicircles_to_deg(v) -> float | None:
    if v is None:
        return None
    return v * (180.0 / 2**31)


def _load_fit(path: Path) -> fitparse.FitFile:
    ff = fitparse.FitFile(str(path))
    ff.parse()
    return ff


def parse_fit_activity(path: Path) -> dict:
    """Parse a FIT file's `session` message into an `activities` row dict."""
    ff = _load_fit(path)
    session = next(ff.get_messages("session"), None)
    if session is None:
        return {"fit_file_path": str(path)}
    s = {f.name: f.value for f in session.fields}

    sport = s.get("sport") or "unknown"
    sub_sport = s.get("sub_sport")

    row = {
        # A FIT file carries no provider id; its identity is the file itself.
        "source": "fit",
        "source_activity_id": None,
        "start_time": _fit_dt(s.get("start_time")),
        "sport": _FIT_SPORT_MAP.get(str(sport), str(sport)),
        "sub_sport": str(sub_sport) if sub_sport else None,
        "duration_s": s.get("total_timer_time"),
        "distance_m": s.get("total_distance"),
        "calories": s.get("total_calories"),
        "elevation_gain_m": s.get("total_ascent"),
        "total_descent_m": s.get("total_descent"),
        "avg_hr": s.get("avg_heart_rate"),
        "max_hr": s.get("max_heart_rate"),
        "min_hr": s.get("min_heart_rate"),
        "avg_cadence_spm": s.get("avg_running_cadence") or s.get("avg_cadence"),
        "max_cadence_spm": s.get("max_running_cadence") or s.get("max_cadence"),
        "avg_stride_length_m": s.get("avg_stride_length"),
        "avg_vertical_oscillation_cm": s.get("avg_vertical_oscillation"),
        "avg_vertical_ratio_pct": s.get("avg_vertical_ratio"),
        "avg_ground_contact_time_ms": s.get("avg_stance_time"),
        "avg_gct_balance_pct": s.get("avg_stance_time_balance"),
        "avg_power_w": s.get("avg_power"),
        "np_power_w": s.get("normalized_power"),
        "intensity_factor": s.get("intensity_factor"),
        "tss": s.get("training_stress_score"),
        "total_strokes": s.get("total_strokes"),
        "pool_length_m": s.get("pool_length"),
        "fit_file_path": str(path),
    }
    return row


def parse_fit_records(path: Path) -> Iterator[dict]:
    """Yield per-point activity records from a FIT file."""
    ff = _load_fit(path)
    for msg in ff.get_messages("record"):
        d = {f.name: f.value for f in msg.fields}
        yield {
            "timestamp": _fit_dt(d.get("timestamp")),
            "hr": d.get("heart_rate"),
            "pace_s_per_km": (1000.0 / d["speed"]) if d.get("speed") else None,
            "power_w": d.get("power"),
            "cadence_spm": d.get("cadence"),
            "altitude_m": d.get("altitude") or d.get("enhanced_altitude"),
            "lat": _semicircles_to_deg(d.get("position_lat")),
            "lon": _semicircles_to_deg(d.get("position_long")),
            "temperature_c": d.get("temperature"),
        }


def _ms_to_iso(ms: Any) -> str | None:
    """Epoch milliseconds -> ISO-8601 UTC string."""
    if ms is None:
        return None
    try:
        return datetime.fromtimestamp(float(ms) / 1000.0, UTC).isoformat()
    except (TypeError, ValueError, OSError):
        return None


def parse_api_streams(
    payload: dict[str, Any],
    *,
    sport: str | None = None,
) -> Iterator[dict]:
    """Yield canonical rows from Garmin's ``/activity/<id>/details`` payload.

    ``sport`` is required to interpret cadence without corrupting another
    activity family: running's ``directRunCadence`` is half cadence, walking's
    value is already steps/minute, and cycling is rpm. A missing/unknown sport
    preserves the legacy descriptor precedence without applying a multiplier.
    Output otherwise matches :func:`parse_fit_records`.
    """
    descs = payload.get("metricDescriptors") or []
    rows = payload.get("activityDetailMetrics") or []
    idx: dict[str, int] = {}
    for desc in descs:
        key, i = desc.get("key"), desc.get("metricsIndex")
        if key is not None and i is not None:
            idx[key] = i

    def g(metrics: list, key: str) -> Any:
        i = idx.get(key)
        if i is None or i >= len(metrics):
            return None
        return metrics[i]

    def cadence(metrics: list) -> int | float | None:
        def numeric(key: str) -> int | float | None:
            value = g(metrics, key)
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and isfinite(value)
                and value >= 0
            ):
                return value
            return None

        run = numeric("directRunCadence")
        doubled = numeric("directDoubleCadence")
        bike = numeric("directBikeCadence")
        if sport in GARMIN_STRIDE_CADENCE_SPORTS:
            if doubled is not None:
                return doubled
            if run is not None:
                return run * 2
            return bike
        if sport in _WALKING_CADENCE_SPORTS:
            return run if run is not None else doubled if doubled is not None else bike
        if sport in _CYCLING_CADENCE_SPORTS:
            return bike if bike is not None else run if run is not None else doubled
        return run if run is not None else doubled if doubled is not None else bike

    for r in rows:
        m = r.get("metrics") or []
        ts = _ms_to_iso(g(m, "directTimestamp"))
        if ts is None:
            continue
        speed = g(m, "directSpeed")
        yield {
            "timestamp": ts,
            "hr": g(m, "directHeartRate"),
            "pace_s_per_km": (1000.0 / speed) if speed else None,
            "power_w": g(m, "directPower"),
            "cadence_spm": cadence(m),
            "altitude_m": g(m, "directElevation"),
            "lat": g(m, "directLatitude"),
            "lon": g(m, "directLongitude"),
            "temperature_c": g(m, "directAirTemperature"),
            # Fetched on every sync and previously discarded. Performance
            # condition in particular has no other source: it is absent from
            # the activity summary, which is why that column has never held a
            # value. See migration 029.
            "performance_condition": g(m, "directPerformanceCondition"),
            "stamina_available_pct": g(m, "directAvailableStamina"),
            "stamina_potential_pct": g(m, "directPotentialStamina"),
            "body_battery": g(m, "directBodyBattery"),
            "distance_m": g(m, "sumDistance"),
        }


def summarise_api_streams(payload: dict[str, Any]) -> dict[str, Any]:
    """Activity-level values that only exist inside the stream.

    Garmin Connect reports an activity's performance condition as a range —
    "-3/±0" is the minimum and maximum of the series. Reducing it here means
    the activity row can answer without re-scanning thousands of samples.

    Returns only the keys it could compute, so the caller's fill-only upsert
    does not overwrite a stored value with None for a stream that lacked the
    series.
    """
    values = [
        row["performance_condition"]
        for row in parse_api_streams(payload)
        if isinstance(row.get("performance_condition"), (int, float))
        and not isinstance(row.get("performance_condition"), bool)
    ]
    if not values:
        return {}
    return {
        "performance_condition": float(values[-1]),
        "performance_condition_min": float(min(values)),
        "performance_condition_max": float(max(values)),
    }


def parse_api_laps(payload: Any) -> list[dict]:
    """Parse the typed-splits payload into activity_laps rows."""
    if not isinstance(payload, dict):
        raise ValueError("activity laps payload must be a JSON object")
    splits = payload.get("splits") or payload.get("lapDTOs") or []
    if not isinstance(splits, list):
        raise ValueError("activity laps payload splits must be a JSON array")
    out: list[dict] = []
    for i, s in enumerate(splits):
        if not isinstance(s, dict):
            raise ValueError("activity laps payload contains a non-object split")
        speed = s.get("averageSpeed")
        out.append(
            {
                "lap_index": i,
                "duration_s": s.get("duration") or s.get("elapsedDuration"),
                "distance_m": s.get("distance"),
                "avg_hr": s.get("averageHR") or s.get("averageHr"),
                "avg_pace_s_per_km": (1000.0 / speed) if speed else None,
                "avg_power_w": s.get("averagePower"),
            }
        )
    return out


def parse_api_zones(payload: Any) -> list[dict]:
    """Parse the HR-in-timezones payload into activity_zones rows (zone_type='hr')."""
    zones = payload if isinstance(payload, list) else (payload or {}).get("zones") or []
    out: list[dict] = []
    for z in zones:
        out.append(
            {
                "zone_type": "hr",
                "zone_index": z.get("zoneNumber"),
                "time_s": z.get("secsInZone"),
                "low_bound": z.get("zoneLowBoundary"),
                "high_bound": z.get("zoneHighBoundary"),
            }
        )
    return out


def parse_fit_laps(path: Path) -> list[dict]:
    """Return manual/auto laps from a FIT file."""
    ff = _load_fit(path)
    out: list[dict] = []
    for i, msg in enumerate(ff.get_messages("lap")):
        d = {f.name: f.value for f in msg.fields}
        out.append({
            "lap_index": i,
            "duration_s": d.get("total_timer_time"),
            "distance_m": d.get("total_distance"),
            "avg_hr": d.get("avg_heart_rate"),
            "avg_power_w": d.get("avg_power"),
        })
    return out
