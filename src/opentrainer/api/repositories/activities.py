"""Scoped SQL queries for activity browsing and calendar data.

The repository deliberately returns small dictionaries rather than the
analytics application's wide pandas bundle.  Query predicates are assembled
from fixed SQL fragments and bound parameters; only the sort expression comes
from an explicit allowlist.
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

from opentrainer.analysis import db
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.config import Config

SORT_EXPRESSIONS: dict[str, str] = {
    "date_desc": "a.start_time DESC, a.id DESC",
    "date_asc": "a.start_time ASC, a.id ASC",
    "distance_desc": "a.distance_m DESC, a.id DESC",
    "distance_asc": "a.distance_m ASC, a.id ASC",
    "load_desc": "COALESCE(an.trimp, a.exercise_load, a.tss) DESC, a.id DESC",
    "load_asc": "COALESCE(an.trimp, a.exercise_load, a.tss) ASC, a.id ASC",
}

_BASE_FROM = """
FROM activities AS a
LEFT JOIN activity_annotations AS ann ON ann.activity_id = a.id
LEFT JOIN activity_types AS aty ON aty.id = ann.activity_type_id
LEFT JOIN activity_analysis AS an ON an.activity_id = a.id
"""

_ITEM_CTES = """
WITH tag_agg AS (
    SELECT at.activity_id,
           json_group_array(
               json_object('id', t.id, 'name', t.name, 'color', t.color)
           ) AS tags_json
    FROM activity_tags AS at
    JOIN tags AS t ON t.id = at.tag_id
    GROUP BY at.activity_id
), equipment_agg AS (
    SELECT ae.activity_id,
           json_group_array(
               json_object(
                   'id', ei.id,
                   'category_id', ec.id,
                   'category', ec.name,
                   'name', ei.name,
                   'brand', ei.brand
               )
           ) AS equipment_json
    FROM activity_equipment AS ae
    JOIN equipment_items AS ei ON ei.id = ae.equipment_id
    JOIN equipment_categories AS ec ON ec.id = ei.category_id
    GROUP BY ae.activity_id
)
"""


@dataclass(frozen=True)
class ActivityFilters:
    """Validated inputs for the activity list query."""

    from_date: date | None = None
    to_date: date | None = None
    sports: tuple[str, ...] = ()
    tag: str | None = None
    activity_types: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    equipment: tuple[str, ...] = ()
    distance_min_m: float | None = None
    distance_max_m: float | None = None
    load_min: float | None = None
    load_max: float | None = None
    search: str | None = None
    include_excluded: bool = False
    sort: str = "date_desc"
    page: int = 1
    page_size: int = 50


def _local_timezone() -> tzinfo:
    tz = datetime.now().astimezone().tzinfo
    assert tz is not None
    return tz


def _utc_boundary(day: date) -> str:
    local_midnight = datetime.combine(day, time.min, tzinfo=_local_timezone())
    return local_midnight.astimezone(UTC).isoformat()


def _local_date(timestamp: str) -> str:
    value = timestamp.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(_local_timezone()).date().isoformat()


def _validate_filters(filters: ActivityFilters) -> None:
    if filters.sort not in SORT_EXPRESSIONS:
        raise ApiError(
            "invalid_sort",
            "Unsupported activity sort.",
            status_code=400,
            details={"allowed": sorted(SORT_EXPRESSIONS)},
        )
    if filters.from_date and filters.to_date and filters.from_date > filters.to_date:
        raise ApiError(
            "invalid_date_range",
            "The from date must not be later than the to date.",
            status_code=400,
        )
    if filters.page < 1 or filters.page_size < 1 or filters.page_size > 200:
        raise ApiError(
            "invalid_pagination",
            "Page must be positive and page_size must be between 1 and 200.",
            status_code=400,
        )
    for name in (
        "distance_min_m",
        "distance_max_m",
        "load_min",
        "load_max",
    ):
        value = getattr(filters, name)
        if value is not None and not math.isfinite(value):
            raise ApiError(
                "invalid_filter",
                f"{name} must be finite.",
                status_code=400,
            )


def _like_value(value: str) -> str:
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _where_clause(filters: ActivityFilters) -> tuple[str, list[Any]]:
    predicates = ["1 = 1"]
    params: list[Any] = []
    if not filters.include_excluded:
        predicates.append("COALESCE(a.excluded, 0) = 0")
    if filters.from_date:
        predicates.append("a.start_time >= ?")
        params.append(_utc_boundary(filters.from_date))
    if filters.to_date:
        predicates.append("a.start_time < ?")
        params.append(_utc_boundary(filters.to_date + timedelta(days=1)))
    if filters.sports:
        placeholders = ", ".join("?" for _ in filters.sports)
        predicates.append(f"a.sport IN ({placeholders})")
        params.extend(sport.lower() for sport in filters.sports)
    if filters.activity_types:
        placeholders = ", ".join("?" for _ in filters.activity_types)
        predicates.append(f"aty.name COLLATE NOCASE IN ({placeholders})")
        params.extend(filters.activity_types)
    tag_values = filters.tags or ((filters.tag,) if filters.tag else ())
    if tag_values:
        placeholders = ", ".join("?" for _ in tag_values)
        predicates.append(
            f"""
            a.id IN (
                SELECT at.activity_id
                FROM activity_tags AS at INDEXED BY idx_activity_tags_tag
                JOIN tags AS t ON t.id = at.tag_id
                WHERE t.name COLLATE NOCASE IN ({placeholders})
            )
            """
        )
        params.extend(tag_values)
    if filters.equipment:
        placeholders = ", ".join("?" for _ in filters.equipment)
        predicates.append(
            f"""
            a.id IN (
                SELECT ae.activity_id
                FROM activity_equipment AS ae
                JOIN equipment_items AS ei ON ei.id = ae.equipment_id
                WHERE ei.name COLLATE NOCASE IN ({placeholders})
            )
            """
        )
        params.extend(filters.equipment)
    load_expr = "COALESCE(an.trimp, a.exercise_load, a.tss)"
    if filters.distance_min_m is not None:
        predicates.append("a.distance_m >= ?")
        params.append(filters.distance_min_m)
    if filters.distance_max_m is not None:
        predicates.append("a.distance_m <= ?")
        params.append(filters.distance_max_m)
    if filters.load_min is not None:
        predicates.append(f"{load_expr} >= ?")
        params.append(filters.load_min)
    if filters.load_max is not None:
        predicates.append(f"{load_expr} <= ?")
        params.append(filters.load_max)
    if filters.search:
        search = _like_value(filters.search)
        predicates.append(
            """
            (
                COALESCE(ann.title, '') LIKE ? ESCAPE '\\' COLLATE NOCASE
                OR COALESCE(ann.notes, '') LIKE ? ESCAPE '\\' COLLATE NOCASE
                OR COALESCE(ann.route_name, '') LIKE ? ESCAPE '\\' COLLATE NOCASE
                OR a.sport LIKE ? ESCAPE '\\' COLLATE NOCASE
                OR COALESCE(a.sub_sport, '') LIKE ? ESCAPE '\\' COLLATE NOCASE
                OR COALESCE(aty.name, '') LIKE ? ESCAPE '\\' COLLATE NOCASE
                OR EXISTS (
                    SELECT 1
                    FROM activity_tags AS sat
                    JOIN tags AS st ON st.id = sat.tag_id
                    WHERE sat.activity_id = a.id
                      AND st.name LIKE ? ESCAPE '\\' COLLATE NOCASE
                )
                OR EXISTS (
                    SELECT 1
                    FROM activity_equipment AS sae
                    JOIN equipment_items AS sei ON sei.id = sae.equipment_id
                    WHERE sae.activity_id = a.id
                      AND (
                          sei.name LIKE ? ESCAPE '\\' COLLATE NOCASE
                          OR COALESCE(sei.brand, '') LIKE ? ESCAPE '\\' COLLATE NOCASE
                      )
                )
            )
            """
        )
        params.extend([search] * 9)
    return " AND ".join(predicates), params


def _item_sql(filters: ActivityFilters, where: str) -> str:
    return f"""
    {_ITEM_CTES}
    SELECT
        a.id,
        a.source,
        a.source_activity_id,
        a.start_time,
        a.end_time,
        a.sport,
        a.sub_sport,
        a.duration_s,
        a.distance_m,
        a.calories,
        a.elevation_gain_m,
        a.avg_hr,
        a.max_hr,
        a.exercise_load,
        a.tss,
        a.rpe,
        a.feeling,
        a.excluded,
        a.min_hr,
        a.training_effect_aerobic,
        a.training_effect_anaerobic,
        a.training_load_focus,
        a.aerobic_te_label,
        a.anaerobic_te_label,
        a.body_battery_delta,
        a.performance_condition,
        a.performance_condition_min,
        a.performance_condition_max,
        a.moderate_intensity_min,
        a.vigorous_intensity_min,
        a.avg_cadence_spm,
        a.max_cadence_spm,
        a.avg_stride_length_m,
        a.avg_vertical_oscillation_cm,
        a.avg_vertical_ratio_pct,
        a.avg_ground_contact_time_ms,
        a.avg_gct_balance_pct,
        a.avg_running_power_w,
        a.np_running_power_w,
        a.grade_adjusted_pace_s_per_km,
        a.avg_power_w,
        a.np_power_w,
        a.max_power_w,
        a.min_power_w,
        a.intensity_factor,
        a.ftp_at_activity,
        a.total_work_kj,
        a.total_descent_m,
        a.moving_duration_s,
        a.total_steps,
        a.sweat_loss_ml,
        a.weather_temp_c,
        a.weather_temp_max_c,
        a.weather_temp_min_c,
        a.stamina_potential_begin_pct,
        a.stamina_potential_end_pct,
        a.stamina_min_available_pct,
        a.garmin_rpe,
        a.garmin_feel,
        ann.title AS annotation_title,
        ann.notes AS annotation_notes,
        ann.route_name AS annotation_route_name,
        ann.include_in_vo2max AS annotation_include_in_vo2max,
        ann.version AS annotation_version,
        ann.updated_at AS annotation_updated_at,
        aty.id AS activity_type_id,
        aty.name AS activity_type_name,
        aty.sport AS activity_type_sport,
        aty.color AS activity_type_color,
        an.trimp,
        an.trimp_method,
        an.effective_vo2max,
        an.vo2max_method,
        an.aerobic_decoupling,
        an.algorithm_version,
        an.computed_at,
        tag_agg.tags_json,
        equipment_agg.equipment_json
    {_BASE_FROM}
    LEFT JOIN tag_agg ON tag_agg.activity_id = a.id
    LEFT JOIN equipment_agg ON equipment_agg.activity_id = a.id
    WHERE {where}
    ORDER BY {SORT_EXPRESSIONS[filters.sort]}
    LIMIT ? OFFSET ?
    """


def _count_sql(where: str) -> str:
    return f"SELECT COUNT(*) {_BASE_FROM} WHERE {where}"


_METRIC_FIELDS: tuple[str, ...] = (
    "min_hr",
    "training_effect_aerobic",
    "training_effect_anaerobic",
    "training_load_focus",
    "aerobic_te_label",
    "anaerobic_te_label",
    "body_battery_delta",
    "performance_condition",
    "performance_condition_min",
    "performance_condition_max",
    "moderate_intensity_min",
    "vigorous_intensity_min",
    "avg_cadence_spm",
    "max_cadence_spm",
    "avg_stride_length_m",
    "avg_vertical_oscillation_cm",
    "avg_vertical_ratio_pct",
    "avg_ground_contact_time_ms",
    "avg_gct_balance_pct",
    "avg_running_power_w",
    "np_running_power_w",
    "grade_adjusted_pace_s_per_km",
    "avg_power_w",
    "np_power_w",
    "max_power_w",
    "min_power_w",
    "intensity_factor",
    "ftp_at_activity",
    "total_work_kj",
    "total_descent_m",
    "moving_duration_s",
    "total_steps",
    "sweat_loss_ml",
    "weather_temp_c",
    "weather_temp_max_c",
    "weather_temp_min_c",
    "stamina_potential_begin_pct",
    "stamina_potential_end_pct",
    "stamina_min_available_pct",
    "garmin_rpe",
    "garmin_feel",
)

_METRIC_INT_FIELDS: frozenset[str] = frozenset(
    {"min_hr", "moderate_intensity_min", "vigorous_intensity_min", "total_steps",
     "garmin_rpe", "garmin_feel"}
)


def _metrics(row: sqlite3.Row) -> dict[str, Any] | None:
    """The device's own record of this activity, or None when it recorded none.

    Returning None rather than a dictionary of nulls keeps "this device does
    not report running dynamics" distinguishable from "this field happens to
    be absent", and keeps the list payload small for sports that carry few of
    these.
    """
    values: dict[str, Any] = {}
    for field in _METRIC_FIELDS:
        value = row[field]
        if value is None:
            continue
        values[field] = int(value) if field in _METRIC_INT_FIELDS else value
    return values or None


def _json_array(value: str | None) -> list[dict[str, Any]]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return []
    return parsed if isinstance(parsed, list) else []


def _nullable_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _bounded_int(value: Any, minimum: int, maximum: int) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if minimum <= number <= maximum else None


def _activity_item(row: sqlite3.Row) -> dict[str, Any]:
    distance = _nullable_float(row["distance_m"])
    duration = _nullable_float(row["duration_s"])
    pace = None
    if distance and distance > 0 and duration is not None:
        pace = duration / (distance / 1000.0)
    annotation = None
    if row["annotation_version"] is not None:
        annotation = {
            "title": row["annotation_title"],
            "notes": row["annotation_notes"],
            "activity_type_id": row["activity_type_id"],
            "route_name": row["annotation_route_name"],
            "include_in_vo2max": bool(row["annotation_include_in_vo2max"]),
            "version": int(row["annotation_version"] or 1),
            "updated_at": row["annotation_updated_at"],
        }
    activity_type = None
    if row["activity_type_id"] is not None:
        activity_type = {
            "id": int(row["activity_type_id"]),
            "name": row["activity_type_name"],
            "sport": row["activity_type_sport"],
            "color": row["activity_type_color"],
        }
    analysis = None
    if row["algorithm_version"] is not None:
        analysis = {
            "trimp": _nullable_float(row["trimp"]),
            "trimp_method": row["trimp_method"],
            "effective_vo2max": _nullable_float(row["effective_vo2max"]),
            "vo2max_method": row["vo2max_method"],
            "aerobic_decoupling": _nullable_float(row["aerobic_decoupling"]),
            "algorithm_version": row["algorithm_version"],
            "computed_at": row["computed_at"],
        }
    trimp = _nullable_float(row["trimp"])
    exercise_load = _nullable_float(row["exercise_load"])
    tss = _nullable_float(row["tss"])
    load = trimp if trimp is not None else exercise_load
    if load is None:
        load = tss
    return ensure_json_safe(
        {
            "id": int(row["id"]),
            "source": row["source"],
            "source_activity_id": row["source_activity_id"],
            "date": _local_date(row["start_time"]),
            "start_time": row["start_time"],
            "end_time": row["end_time"],
            "sport": row["sport"],
            "sub_sport": row["sub_sport"],
            "title": annotation["title"] if annotation else None,
            "notes": annotation["notes"] if annotation else None,
            "route_name": annotation["route_name"] if annotation else None,
            "distance_m": distance,
            "duration_s": duration,
            "pace_s_per_km": _nullable_float(pace),
            "calories": _nullable_float(row["calories"]),
            "elevation_gain_m": _nullable_float(row["elevation_gain_m"]),
            "avg_hr": row["avg_hr"],
            "max_hr": row["max_hr"],
            "load": load,
            "exercise_load": exercise_load,
            "tss": tss,
            "rpe": _bounded_int(row["rpe"], 1, 10),
            "feeling": _bounded_int(row["feeling"], 1, 5),
            "excluded": bool(row["excluded"]),
            "annotation": annotation,
            "activity_type": activity_type,
            "tags": _json_array(row["tags_json"]),
            "equipment": _json_array(row["equipment_json"]),
            "analysis": analysis,
            "metrics": _metrics(row),
        }
    )


def list_activities(config: Config, filters: ActivityFilters) -> dict[str, Any]:
    """Return a bounded, filter-consistent activity page."""
    _validate_filters(filters)
    where, params = _where_clause(filters)
    offset = (filters.page - 1) * filters.page_size
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        total_row = conn.execute(_count_sql(where), params).fetchone()
        assert total_row is not None
        rows = conn.execute(
            _item_sql(filters, where), params + [filters.page_size, offset]
        ).fetchall()
    return ensure_json_safe(
        {
            "items": [_activity_item(row) for row in rows],
            "page": filters.page,
            "page_size": filters.page_size,
            "total": int(total_row[0]),
        }
    )


def explain_activity_query(config: Config, filters: ActivityFilters) -> list[str]:
    """Expose the fixed count-query plan for repository index tests."""
    _validate_filters(filters)
    where, params = _where_clause(filters)
    with db.connect(config) as conn:
        rows = conn.execute(f"EXPLAIN QUERY PLAN {_count_sql(where)}", params).fetchall()
    return [str(row[3]) for row in rows]


def _calendar_pace(distance_m: Any, duration_s: Any) -> float | None:
    distance = _nullable_float(distance_m)
    duration = _nullable_float(duration_s)
    if not distance or not duration or distance <= 0 or duration <= 0:
        return None
    return duration / (distance / 1000.0)


def _calendar_activity(row: sqlite3.Row) -> dict[str, Any]:
    trimp = _nullable_float(row["trimp"])
    exercise_load = _nullable_float(row["exercise_load"])
    tss = _nullable_float(row["tss"])
    load = trimp if trimp is not None else exercise_load
    if load is None:
        load = tss
    return ensure_json_safe(
        {
            "id": int(row["id"]),
            "sport": row["sport"],
            "title": row["title"],
            "distance_m": _nullable_float(row["distance_m"]),
            "duration_s": _nullable_float(row["duration_s"]),
            "load": load,
            "avg_hr": row["avg_hr"],
            "activity_type": row["activity_type_name"],
            # Derived here rather than in the client so every surface that
            # shows a pace agrees on when one is meaningful: a strength session
            # has a duration and no distance, and 0 m/s is not a pace.
            "pace_s_per_km": _calendar_pace(row["distance_m"], row["duration_s"]),
        }
    )


def _planned_workout(row: sqlite3.Row) -> dict[str, Any]:
    prescription = None
    if row["prescription_json"]:
        try:
            value = json.loads(row["prescription_json"])
            prescription = value if isinstance(value, dict) else None
        except json.JSONDecodeError:
            prescription = None
    return ensure_json_safe(
        {
            "id": int(row["id"]),
            "plan_id": int(row["plan_id"]),
            "date": row["date"],
            "sport": row["sport"],
            "workout_type": row["workout_type"],
            "prescription": prescription,
            "target_load": _nullable_float(row["target_load"]),
            "target_duration_s": _nullable_float(row["target_duration_s"]),
            "status": row["status"],
            "notes": row["notes"],
        }
    )


def activity_calendar(
    config: Config,
    from_date: date,
    to_date: date,
    *,
    plan_id: int | None = None,
) -> dict[str, Any]:
    """Group completed activities and planned workouts by local calendar day."""
    if from_date > to_date:
        raise ApiError(
            "invalid_date_range",
            "The from date must not be later than the to date.",
            status_code=400,
        )
    start = _utc_boundary(from_date)
    end = _utc_boundary(to_date + timedelta(days=1))
    if plan_id is None:
        plan_scope = "p.status = 'active'"
        plan_params: tuple[Any, ...] = ()
    else:
        plan_scope = "p.id = ? AND p.status IN ('draft', 'active')"
        plan_params = (plan_id,)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        activity_rows = conn.execute(
            """
            SELECT a.id, a.start_time, a.sport, ann.title, a.distance_m,
                   a.duration_s, a.exercise_load, a.tss, an.trimp,
                   a.avg_hr, aty.name AS activity_type_name
            FROM activities AS a
            LEFT JOIN activity_annotations AS ann ON ann.activity_id = a.id
            LEFT JOIN activity_analysis AS an ON an.activity_id = a.id
            LEFT JOIN activity_types AS aty ON aty.id = ann.activity_type_id
            WHERE COALESCE(a.excluded, 0) = 0
              AND a.start_time >= ?
              AND a.start_time < ?
            ORDER BY a.start_time, a.id
            """,
            (start, end),
        ).fetchall()
        note_rows = conn.execute(
            """
            SELECT date, note, mental_state, fatigue, stress, soreness
            FROM daily_notes
            WHERE date >= ? AND date <= ?
            """,
            (from_date.isoformat(), to_date.isoformat()),
        ).fetchall()
        planned_rows = conn.execute(
            f"""
            SELECT w.id, w.plan_id, w.date, w.sport, w.workout_type,
                   w.prescription_json, w.target_load, w.target_duration_s,
                   w.status, w.notes
            FROM plan_workouts AS w
            JOIN training_plans AS p ON p.id = w.plan_id
            WHERE w.date >= ? AND w.date <= ?
              AND {plan_scope}
            ORDER BY w.date, w.id
            """,
            (from_date.isoformat(), to_date.isoformat(), *plan_params),
        ).fetchall()

    days: dict[str, dict[str, Any]] = {}
    day = from_date
    while day <= to_date:
        key = day.isoformat()
        days[key] = {
            "date": key,
            "summary": {
                "activity_count": 0,
                "distance_m": 0.0,
                "duration_s": 0.0,
                "load": 0.0,
            },
            "activities": [],
            "planned_workouts": [],
            # A day's own record of how it felt. The endpoint to write one has
            # existed all along; nothing surfaced it, so the table stayed empty.
            "note": None,
        }
        day += timedelta(days=1)

    for row in activity_rows:
        key = _local_date(row["start_time"])
        if key not in days:
            continue
        item = _calendar_activity(row)
        summary = days[key]["summary"]
        summary["activity_count"] += 1
        summary["distance_m"] += item["distance_m"] or 0.0
        summary["duration_s"] += item["duration_s"] or 0.0
        summary["load"] += item["load"] or 0.0
        days[key]["activities"].append(item)
    for row in planned_rows:
        days[row["date"]]["planned_workouts"].append(_planned_workout(row))
    for row in note_rows:
        if row["date"] in days:
            days[row["date"]]["note"] = {
                "note": row["note"],
                "mental_state": row["mental_state"],
                "fatigue": row["fatigue"],
                "stress": row["stress"],
                "soreness": row["soreness"],
            }

    return ensure_json_safe(
        {"from": from_date.isoformat(), "to": to_date.isoformat(), "days": list(days.values())}
    )
