"""Scoped activity detail, stream, and local metadata repositories."""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from opentrainer.analysis import constants as C
from opentrainer.analysis import db
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.api.services.activity_intensity import load_activity_intensity
from opentrainer.config import Config
from opentrainer.db import analysis_snapshots as snapshot_repo
from opentrainer.laps import effective_lap_classification

from .activities import (
    ActivityFilters,
    _activity_item,
    _item_sql,
    _nullable_float,
    _validate_filters,
    _where_clause,
)

STREAM_COLUMNS: dict[str, str] = {
    "hr": "hr",
    "pace_s_per_km": "pace_s_per_km",
    "power_w": "power_w",
    "cadence_spm": "cadence_spm",
    "altitude_m": "altitude_m",
    "temperature_c": "temperature_c",
}
ZONE_TYPES = frozenset({"hr", "power", "pace"})


def _activity_not_found(activity_id: int) -> ApiError:
    return ApiError(
        "activity_not_found",
        "Activity was not found.",
        status_code=404,
        details={"activity_id": activity_id},
    )


def _local_date(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    local_tz = datetime.now().astimezone().tzinfo
    assert local_tz is not None
    return parsed.astimezone(local_tz).date().isoformat()


def get_activity(config: Config, activity_id: int) -> dict[str, Any] | None:
    """Return an explicit, raw-free activity summary for a detail page."""
    filters = ActivityFilters(include_excluded=True, page_size=1)
    _validate_filters(filters)
    where, params = _where_clause(filters)
    where += " AND a.id = ?"
    params.append(activity_id)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(_item_sql(filters, where), params + [1, 0]).fetchone()
    return _activity_item(row) if row is not None else None


def _require_activity(conn: sqlite3.Connection, activity_id: int) -> None:
    if conn.execute("SELECT 1 FROM activities WHERE id = ?", (activity_id,)).fetchone() is None:
        raise _activity_not_found(activity_id)


def _lap_item(row: sqlite3.Row) -> dict[str, Any]:
    classification = effective_lap_classification(
        duration_s=row["duration_s"],
        distance_m=row["distance_m"],
        lap_kind=row["lap_kind"],
        quality_flag=row["quality_flag"],
        is_canonical=row["is_canonical"],
    )
    return {
        "lap_index": int(row["lap_index"]),
        "duration_s": _nullable_float(row["duration_s"]),
        "distance_m": _nullable_float(row["distance_m"]),
        "avg_hr": row["avg_hr"],
        "avg_pace_s_per_km": _nullable_float(row["avg_pace_s_per_km"]),
        "avg_power_w": _nullable_float(row["avg_power_w"]),
        "source": row["source"],
        "lap_kind": classification.lap_kind,
        "quality_flag": classification.quality_flag,
        "is_canonical": classification.is_canonical,
        "provenance": {
            "source_lap_key": row["source_lap_key"],
            "archive_capture_id": row["archive_capture_id"],
        },
    }


def _lap_coverage(
    row: sqlite3.Row | None,
    *,
    projected_count: int,
) -> dict[str, Any]:
    if row is None:
        return {
            "state": "present" if projected_count else "unknown",
            "source": "legacy_projection" if projected_count else None,
            "parser_version": None,
            "item_count": projected_count,
            "checked_at": None,
            "last_success_at": None,
            "error_code": None,
            "error_message": None,
        }
    return {
        "state": row["state"],
        "source": row["source"],
        "parser_version": row["parser_version"],
        "item_count": int(row["item_count"]),
        "checked_at": row["checked_at"],
        "last_success_at": row["last_success_at"],
        "error_code": row["error_code"],
        "error_message": row["error_message"],
    }


def get_laps(
    config: Config,
    activity_id: int,
    *,
    raw: bool = False,
) -> dict[str, Any]:
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        _require_activity(conn, activity_id)
        rows = conn.execute(
            """
            SELECT lap_index, duration_s, distance_m, avg_hr,
                   avg_pace_s_per_km, avg_power_w, source, source_lap_key,
                   archive_capture_id, lap_kind, quality_flag, is_canonical
            FROM activity_laps
            WHERE activity_id = ?
            ORDER BY lap_index
            """,
            (activity_id,),
        ).fetchall()
        coverage_row = conn.execute(
            """
            SELECT state, source, parser_version, item_count, checked_at,
                   last_success_at, error_code, error_message
            FROM activity_data_coverage
            WHERE activity_id = ? AND domain = 'laps'
            """,
            (activity_id,),
        ).fetchone()
    items = [_lap_item(row) for row in rows]
    canonical_items = [
        item
        for row, item in zip(rows, items, strict=True)
        if bool(row["is_canonical"]) and item["is_canonical"]
    ]
    return ensure_json_safe(
        {
            "activity_id": activity_id,
            "raw": raw,
            "canonical_count": len(canonical_items),
            "hidden_count": len(items) - len(canonical_items),
            "coverage": _lap_coverage(coverage_row, projected_count=len(items)),
            "items": items if raw else canonical_items,
        }
    )


def get_zones(config: Config, activity_id: int, zone_type: str | None = None) -> dict[str, Any]:
    if zone_type is not None and zone_type not in ZONE_TYPES:
        raise ApiError(
            "invalid_zone_type",
            "Unsupported zone type.",
            status_code=400,
            details={"allowed": sorted(ZONE_TYPES)},
        )
    predicates = ["activity_id = ?"]
    params: list[Any] = [activity_id]
    if zone_type is not None:
        predicates.append("zone_type = ?")
        params.append(zone_type)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        _require_activity(conn, activity_id)
        rows = conn.execute(
            """
            SELECT zone_type, zone_index, time_s, low_bound, high_bound
            FROM activity_zones
            WHERE """
            + " AND ".join(predicates)
            + " ORDER BY zone_type, zone_index",
            params,
        ).fetchall()
    return ensure_json_safe(
        {
            "activity_id": activity_id,
            "items": [
                {
                    "zone_type": row["zone_type"],
                    "zone_index": int(row["zone_index"]),
                    "time_s": _nullable_float(row["time_s"]),
                    "low_bound": _nullable_float(row["low_bound"]),
                    "high_bound": _nullable_float(row["high_bound"]),
                }
                for row in rows
            ],
        }
    )


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _elapsed_points(rows: Sequence[sqlite3.Row]) -> list[float]:
    if not rows:
        return []
    start = _timestamp(str(rows[0]["timestamp"]))
    return [(_timestamp(str(row["timestamp"])) - start).total_seconds() for row in rows]


def _select_indices(
    points: Sequence[dict[str, Any]],
    max_points: int,
    fields: Sequence[str],
    transition_fields: Sequence[str] = (),
) -> list[int]:
    """Select bounded presentation points, prioritising semantic transitions."""
    count = len(points)
    if count <= max_points:
        return list(range(count))
    selected = {0, count - 1}
    transitions: list[int] = []
    for index in range(1, count):
        if bool(points[index].get("segment_break_before")) or any(
            points[index - 1].get(field) != points[index].get(field) for field in transition_fields
        ):
            transitions.append(index)
    for index in transitions:
        if len(selected) >= max_points:
            break
        selected.add(index)
    for index in transitions:
        for neighbor in (index - 1, index + 1):
            if len(selected) >= max_points:
                break
            if 0 <= neighbor < count:
                selected.add(neighbor)
        if len(selected) >= max_points:
            break
    global_extrema: list[int] = []
    local_extrema: list[tuple[float, int]] = []
    for field in fields:
        values: list[tuple[int, float]] = []
        for index, point in enumerate(points):
            value = _finite_value(point.get(field))
            if value is not None:
                values.append((index, value))
        if not values:
            continue
        global_extrema.extend([min(values, key=lambda item: item[1])[0]])
        global_extrema.extend([max(values, key=lambda item: item[1])[0]])
        for index in range(1, count - 1):
            previous = points[index - 1].get(field)
            current = points[index].get(field)
            following = points[index + 1].get(field)
            previous_f = _finite_value(previous)
            current_f = _finite_value(current)
            following_f = _finite_value(following)
            if None in (previous_f, current_f, following_f):
                continue
            assert previous_f is not None
            assert current_f is not None
            assert following_f is not None
            if (current_f - previous_f) * (following_f - current_f) < 0:
                prominence = abs(current_f - (previous_f + following_f) / 2.0)
                local_extrema.append((prominence, index))
    for index in global_extrema:
        if len(selected) >= max_points:
            break
        selected.add(index)
    for _prominence, index in sorted(local_extrema, reverse=True):
        if len(selected) >= max_points:
            break
        selected.add(index)
    if len(selected) < max_points:
        for step in range(max_points):
            index = round(step * (count - 1) / max(max_points - 1, 1))
            selected.add(index)
            if len(selected) >= max_points:
                break
    return sorted(selected)[:max_points]


def _finite_value(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def get_route(config: Config, activity_id: int, max_points: int = 2000) -> dict[str, Any]:
    intensity = load_activity_intensity(config, activity_id)
    annotations = {point.timestamp: point for point in intensity.analysis.points}
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        _require_activity(conn, activity_id)
        rows = conn.execute(
            """
            SELECT timestamp, lat, lon, pace_s_per_km
            FROM activity_records
            WHERE activity_id = ? AND lat IS NOT NULL AND lon IS NOT NULL
            ORDER BY timestamp
            """,
            (activity_id,),
        ).fetchall()
    elapsed = _elapsed_points(rows)
    points: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        annotation = annotations.get(_timestamp(str(row["timestamp"])))
        point: dict[str, Any] = {
            "timestamp": str(row["timestamp"]),
            "elapsed_s": annotation.elapsed_s if annotation else elapsed[index],
            "lat": _nullable_float(row["lat"]),
            "lon": _nullable_float(row["lon"]),
            "pace_s_per_km": _nullable_float(row["pace_s_per_km"]),
            "pace_zone": annotation.pace_zone if annotation else None,
            "movement_state": annotation.movement_state if annotation else None,
            "segment_break_before": annotation.segment_break_before if annotation else False,
        }
        if point["lat"] is not None and point["lon"] is not None:
            points.append(point)
    for index in range(1, len(points)):
        if (
            points[index]["elapsed_s"] - points[index - 1]["elapsed_s"]
            > C.ACTIVITY_INTENSITY_MAX_GAP_S
        ):
            points[index]["segment_break_before"] = True
    indices = _select_indices(
        points,
        max_points,
        ("lat", "lon"),
        ("pace_zone", "movement_state"),
    )
    sampled = [points[index] for index in indices]
    return ensure_json_safe(
        {
            "activity_id": activity_id,
            "source_point_count": len(points),
            "downsampled": len(sampled) < len(points),
            "points": sampled,
        }
    )


def _normalise_series(series: Sequence[str] | None) -> list[str]:
    if not series:
        return list(STREAM_COLUMNS)
    values = [value.strip() for entry in series for value in entry.split(",") if value.strip()]
    invalid = sorted(set(values) - set(STREAM_COLUMNS))
    if invalid:
        raise ApiError(
            "invalid_stream_series",
            "Unsupported stream series.",
            status_code=400,
            details={"invalid": invalid, "allowed": list(STREAM_COLUMNS)},
        )
    return list(dict.fromkeys(values))


def get_streams(
    config: Config,
    activity_id: int,
    series: Sequence[str] | None = None,
    max_points: int = 2000,
) -> dict[str, Any]:
    selected = _normalise_series(series)
    intensity = load_activity_intensity(config, activity_id)
    annotations = {point.timestamp: point for point in intensity.analysis.points}
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        _require_activity(conn, activity_id)
        rows = conn.execute(
            """
            SELECT timestamp, hr, pace_s_per_km, power_w, cadence_spm,
                   altitude_m, temperature_c
            FROM activity_records
            WHERE activity_id = ?
            ORDER BY timestamp
            """,
            (activity_id,),
        ).fetchall()
    elapsed = _elapsed_points(rows)
    output: dict[str, list[dict[str, Any]]] = {}
    available: list[str] = []
    for name, column in STREAM_COLUMNS.items():
        if any(_nullable_float(row[column]) is not None for row in rows):
            available.append(name)
    for name in selected:
        points: list[dict[str, Any]] = []
        for index, row in enumerate(rows):
            annotation = annotations.get(_timestamp(str(row["timestamp"])))
            point = {
                "timestamp": str(row["timestamp"]),
                "elapsed_s": elapsed[index],
                "value": _nullable_float(row[STREAM_COLUMNS[name]]),
                "hr_zone": annotation.hr_zone if annotation else None,
                "pace_zone": annotation.pace_zone if annotation else None,
                "power_zone": annotation.power_zone if annotation else None,
                "cadence_band": annotation.cadence_band if annotation else None,
                "movement_state": annotation.movement_state if annotation else None,
                "segment_break_before": annotation.segment_break_before if annotation else False,
            }
            if point["value"] is not None:
                points.append(point)
        for index in range(1, len(points)):
            if (
                points[index]["elapsed_s"] - points[index - 1]["elapsed_s"]
                > C.ACTIVITY_INTENSITY_MAX_GAP_S
            ):
                points[index]["segment_break_before"] = True
        transition_field = {
            "hr": "hr_zone",
            "pace_s_per_km": "pace_zone",
            "power_w": "power_zone",
            "cadence_spm": "cadence_band",
        }.get(name)
        transition_fields = tuple(
            field for field in (transition_field, "movement_state") if field is not None
        )
        indices = _select_indices(points, max_points, ("value",), transition_fields)
        output[name] = [points[index] for index in indices]
    # ``max_points`` is a per-series presentation bound.  Report the largest
    # returned series length, not the sum of scalar arrays, so this count stays
    # comparable to ``source_point_count`` and never exceeds the query bound.
    returned_count = max((len(points) for points in output.values()), default=0)
    downsampled = any(
        len(output[name])
        < sum(_nullable_float(row[STREAM_COLUMNS[name]]) is not None for row in rows)
        for name in selected
    )
    return ensure_json_safe(
        {
            "activity_id": activity_id,
            "source_point_count": len(rows),
            "returned_point_count": returned_count,
            "downsampled": downsampled,
            "available_series": available,
            "series": output,
        }
    )


def _annotation_resource(
    row: sqlite3.Row,
    *,
    rpe: int | None = None,
    feeling: int | None = None,
) -> dict[str, Any]:
    return ensure_json_safe(
        {
            "activity_id": int(row["activity_id"]),
            "title": row["title"],
            "notes": row["notes"],
            "activity_type_id": row["activity_type_id"],
            "route_name": row["route_name"],
            "include_in_vo2max": bool(row["include_in_vo2max"]),
            "rpe": rpe,
            "feeling": feeling,
            "version": int(row["version"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    )


def update_annotation(
    config: Config, activity_id: int, expected_version: int, patch: dict[str, Any]
) -> dict[str, Any]:
    fields = ("title", "notes", "activity_type_id", "route_name", "include_in_vo2max")
    if patch.get("include_in_vo2max", True) is None and "include_in_vo2max" in patch:
        raise ApiError(
            "invalid_annotation",
            "include_in_vo2max must be a boolean.",
            status_code=400,
        )
    for field, upper_bound in (("rpe", 10), ("feeling", 5)):
        value = patch.get(field)
        if (
            field in patch
            and value is not None
            and (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 1
                or value > upper_bound
            )
        ):
            raise ApiError(
                "invalid_subjective_value",
                f"{field} must be null or an integer from 1 through {upper_bound}.",
                status_code=400,
                details={"field": field, "minimum": 1, "maximum": upper_bound},
            )
    conn = db.open_connection(config)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        _require_activity(conn, activity_id)
        row = conn.execute(
            "SELECT * FROM activity_annotations WHERE activity_id = ?",
            (activity_id,),
        ).fetchone()
        current_version = int(row["version"]) if row is not None else 0
        if expected_version != current_version:
            raise ApiError(
                "annotation_conflict",
                "The annotation was changed by another writer.",
                status_code=409,
                details={
                    "expected_version": expected_version,
                    "current_version": current_version,
                },
            )
        now = datetime.now(UTC).isoformat()
        values = {
            field: (
                row[field] if row is not None else (1 if field == "include_in_vo2max" else None)
            )
            for field in fields
        }
        values.update({field: patch[field] for field in fields if field in patch})
        previous_include_in_vo2max = bool(row["include_in_vo2max"]) if row is not None else True
        activity_type_id = values["activity_type_id"]
        if (
            activity_type_id is not None
            and conn.execute(
                "SELECT 1 FROM activity_types WHERE id = ?", (activity_type_id,)
            ).fetchone()
            is None
        ):
            raise ApiError(
                "invalid_activity_type",
                "Activity type was not found.",
                status_code=400,
                details={"activity_type_id": activity_type_id},
            )
        new_version = current_version + 1
        if row is None:
            conn.execute(
                """
                INSERT INTO activity_annotations (
                    activity_id, title, notes, activity_type_id, route_name,
                    include_in_vo2max, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    activity_id,
                    values["title"],
                    values["notes"],
                    values["activity_type_id"],
                    values["route_name"],
                    values["include_in_vo2max"],
                    new_version,
                    now,
                    now,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE activity_annotations
                SET title = ?, notes = ?, activity_type_id = ?, route_name = ?,
                    include_in_vo2max = ?, version = ?, updated_at = ?
                WHERE activity_id = ?
                """,
                (
                    values["title"],
                    values["notes"],
                    values["activity_type_id"],
                    values["route_name"],
                    values["include_in_vo2max"],
                    new_version,
                    now,
                    activity_id,
                ),
            )
        if bool(values["include_in_vo2max"]) != previous_include_in_vo2max:
            start_time = conn.execute(
                "SELECT start_time FROM activities WHERE id = ?", (activity_id,)
            ).fetchone()
            assert start_time is not None
            snapshot_repo.mark_invalidated(
                conn,
                scope="activity",
                activity_id=activity_id,
                from_date=_local_date(str(start_time[0])),
                reason="activity_annotation_changed",
            )
        saved = conn.execute(
            "SELECT * FROM activity_annotations WHERE activity_id = ?",
            (activity_id,),
        ).fetchone()
        assert saved is not None
        subjective_fields = {field: patch[field] for field in ("rpe", "feeling") if field in patch}
        if subjective_fields:
            assignments = ", ".join(f"{field} = ?" for field in subjective_fields)
            conn.execute(
                f"UPDATE activities SET {assignments} WHERE id = ?",
                (*subjective_fields.values(), activity_id),
            )
        subjective = conn.execute(
            "SELECT rpe, feeling FROM activities WHERE id = ?",
            (activity_id,),
        ).fetchone()
        assert subjective is not None
        record_local_event(
            conn,
            aggregate_type="activity",
            aggregate_key=str(activity_id),
            event_type="activity.annotation.updated",
            projection_table="activity_annotations",
            projection_key={"activity_id": activity_id},
            projection_values={
                "title": saved["title"],
                "notes": saved["notes"],
                "activity_type_id": saved["activity_type_id"],
                "route_name": saved["route_name"],
                "include_in_vo2max": int(saved["include_in_vo2max"]),
                "version": int(saved["version"]),
                "created_at": saved["created_at"],
                "updated_at": saved["updated_at"],
            },
            details={"expected_version": expected_version},
            occurred_at=str(saved["updated_at"]),
        )
        if subjective_fields:
            record_local_event(
                conn,
                aggregate_type="activity",
                aggregate_key=str(activity_id),
                event_type="activity.subjective.updated",
                projection_table="activities",
                projection_key={"id": activity_id},
                projection_values={
                    "rpe": subjective["rpe"],
                    "feeling": subjective["feeling"],
                },
                projection_operation="update",
                occurred_at=str(saved["updated_at"]),
            )
        conn.commit()
        return _annotation_resource(
            saved,
            rpe=subjective["rpe"],
            feeling=subjective["feeling"],
        )
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _normalise_ids(values: Sequence[int]) -> list[int]:
    return list(dict.fromkeys(int(value) for value in values))


def _record_relation_events(
    conn: sqlite3.Connection,
    *,
    activity_id: int,
    relation_table: str,
    relation_column: str,
    previous: set[int],
    wanted: Sequence[int],
    event_subject: str,
) -> None:
    current = set(wanted)
    for relation_id in sorted(previous - current):
        record_local_event(
            conn,
            aggregate_type="activity",
            aggregate_key=str(activity_id),
            event_type=f"activity.{event_subject}.removed",
            projection_table=relation_table,
            projection_key={
                "activity_id": activity_id,
                relation_column: relation_id,
            },
            projection_operation="delete",
        )
    for relation_id in sorted(current - previous):
        record_local_event(
            conn,
            aggregate_type="activity",
            aggregate_key=str(activity_id),
            event_type=f"activity.{event_subject}.assigned",
            projection_table=relation_table,
            projection_key={
                "activity_id": activity_id,
                relation_column: relation_id,
            },
        )


def _replace_relation(
    config: Config,
    activity_id: int,
    ids: Sequence[int],
    *,
    target_table: str,
    relation_table: str,
    relation_column: str,
    error_code: str,
    event_subject: str,
) -> list[int]:
    wanted = _normalise_ids(ids)
    conn = db.open_connection(config)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        _require_activity(conn, activity_id)
        previous = {
            int(row[0])
            for row in conn.execute(
                f"SELECT {relation_column} FROM {relation_table} WHERE activity_id = ?",
                (activity_id,),
            ).fetchall()
        }
        if wanted:
            placeholders = ", ".join("?" for _ in wanted)
            found = {
                int(row[0])
                for row in conn.execute(
                    f"SELECT id FROM {target_table} WHERE id IN ({placeholders})", wanted
                ).fetchall()
            }
        else:
            found = set()
        missing = sorted(set(wanted) - found)
        if missing:
            raise ApiError(
                error_code,
                "One or more referenced records were not found.",
                status_code=400,
                details={"missing": missing},
            )
        conn.execute(f"DELETE FROM {relation_table} WHERE activity_id = ?", (activity_id,))
        conn.executemany(
            f"INSERT INTO {relation_table} (activity_id, {relation_column}) VALUES (?, ?)",
            [(activity_id, value) for value in wanted],
        )
        _record_relation_events(
            conn,
            activity_id=activity_id,
            relation_table=relation_table,
            relation_column=relation_column,
            previous=previous,
            wanted=wanted,
            event_subject=event_subject,
        )
        conn.commit()
        return wanted
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def replace_tags(config: Config, activity_id: int, tag_ids: Sequence[int]) -> dict[str, Any]:
    _replace_relation(
        config,
        activity_id,
        tag_ids,
        target_table="tags",
        relation_table="activity_tags",
        relation_column="tag_id",
        error_code="invalid_tag_ids",
        event_subject="tag",
    )
    with db.connect(config) as conn:
        rows = conn.execute(
            """
            SELECT t.id, t.name, t.color
            FROM tags AS t JOIN activity_tags AS at ON at.tag_id = t.id
            WHERE at.activity_id = ? ORDER BY t.name COLLATE NOCASE
            """,
            (activity_id,),
        ).fetchall()
    return ensure_json_safe(
        {
            "activity_id": activity_id,
            "tags": [{"id": int(row[0]), "name": row[1], "color": row[2]} for row in rows],
        }
    )


def replace_equipment(
    config: Config, activity_id: int, equipment_ids: Sequence[int]
) -> dict[str, Any]:
    wanted = _normalise_ids(equipment_ids)
    conn = db.open_connection(config)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        _require_activity(conn, activity_id)
        existing = {
            int(row[0])
            for row in conn.execute(
                "SELECT equipment_id FROM activity_equipment WHERE activity_id = ?",
                (activity_id,),
            ).fetchall()
        }
        rows = []
        if wanted:
            placeholders = ", ".join("?" for _ in wanted)
            rows = conn.execute(
                """
                SELECT ei.id, ei.category_id, ei.active, ec.selection_mode
                FROM equipment_items AS ei
                JOIN equipment_categories AS ec ON ec.id = ei.category_id
                WHERE ei.id IN ("""
                + placeholders
                + ")",
                wanted,
            ).fetchall()
        found = {int(row[0]) for row in rows}
        missing = sorted(set(wanted) - found)
        if missing:
            raise ApiError(
                "invalid_equipment_ids",
                "One or more referenced records were not found.",
                status_code=400,
                details={"missing": missing},
            )
        single_counts: dict[int, int] = {}
        for row in rows:
            if row[3] == "single":
                single_counts[int(row[1])] = single_counts.get(int(row[1]), 0) + 1
        duplicate_categories = sorted(
            category_id for category_id, count in single_counts.items() if count > 1
        )
        if duplicate_categories:
            raise ApiError(
                "equipment_selection_conflict",
                "A single-selection equipment category accepts only one item per activity.",
                status_code=400,
                details={"category_ids": duplicate_categories},
            )
        retired = sorted(
            int(row[0]) for row in rows if not bool(row[2]) and int(row[0]) not in existing
        )
        if retired:
            raise ApiError(
                "equipment_retired",
                "Retired equipment may remain on historical activities but cannot be "
                "newly assigned.",
                status_code=400,
                details={"equipment_ids": retired},
            )
        conn.execute("DELETE FROM activity_equipment WHERE activity_id = ?", (activity_id,))
        conn.executemany(
            "INSERT INTO activity_equipment (activity_id, equipment_id) VALUES (?, ?)",
            [(activity_id, value) for value in wanted],
        )
        _record_relation_events(
            conn,
            activity_id=activity_id,
            relation_table="activity_equipment",
            relation_column="equipment_id",
            previous=existing,
            wanted=wanted,
            event_subject="equipment",
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    with db.connect(config) as conn:
        rows = conn.execute(
            """
            SELECT ei.id, ei.category_id, ec.name, ei.name, ei.brand
            FROM equipment_items AS ei
            JOIN equipment_categories AS ec ON ec.id = ei.category_id
            JOIN activity_equipment AS ae ON ae.equipment_id = ei.id
            WHERE ae.activity_id = ? ORDER BY ec.name COLLATE NOCASE, ei.name COLLATE NOCASE
            """,
            (activity_id,),
        ).fetchall()
    return ensure_json_safe(
        {
            "activity_id": activity_id,
            "equipment": [
                {
                    "id": int(row[0]),
                    "category_id": int(row[1]),
                    "category": row[2],
                    "name": row[3],
                    "brand": row[4],
                }
                for row in rows
            ],
        }
    )
