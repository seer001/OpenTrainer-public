"""SQL access for persisted analysis snapshots and recovery writes."""

from __future__ import annotations

import math
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from opentrainer.analysis import constants as C
from opentrainer.analysis import db
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.activities import _utc_boundary
from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.config import Config
from opentrainer.db import analysis_snapshots as snapshot_repo
from opentrainer.db.migrate import (
    ApplicationUpgradeRequired,
    SchemaUpgradeRequired,
    require_current_schema,
)

_DAILY_COLUMNS = (
    "date",
    "ctl",
    "atl",
    "tsb",
    "ctl_pct_all_time_max",
    "atl_pct_all_time_max",
    "ac_ratio",
    "monotony",
    "training_strain",
    "effective_vo2max_shape",
    "marathon_shape",
    "recovery_score",
    "recovery_band",
    "algorithm_version",
    "computed_at",
)


def finite_or_none(value: Any) -> float | None:
    """Coerce to float, or None for anything absent, unparseable or non-finite."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _daily_row(row: sqlite3.Row) -> dict[str, Any]:
    numeric = set(_DAILY_COLUMNS[1:12])
    return ensure_json_safe(
        {
            column: (finite_or_none(row[column]) if column in numeric else row[column])
            for column in _DAILY_COLUMNS
        }
    )


def get_analysis_freshness(
    config: Config,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    include_daily: bool = True,
    include_activity: bool = False,
    activity_id: int | None = None,
) -> dict[str, Any]:
    with db.connect(config) as conn:
        return snapshot_repo.snapshot_freshness(
            conn,
            algorithm_version=C.CURRENT_ALGORITHM_VERSION,
            from_date=from_date,
            to_date=to_date,
            include_daily=include_daily,
            include_activity=include_activity,
            activity_id=activity_id,
        )


def require_analysis_current(
    config: Config,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    include_daily: bool = True,
    include_activity: bool = False,
    activity_id: int | None = None,
) -> dict[str, Any]:
    try:
        require_current_schema(config.db_path)
    except (SchemaUpgradeRequired, ApplicationUpgradeRequired) as exc:
        older = isinstance(exc, SchemaUpgradeRequired)
        raise ApiError(
            "schema_upgrade_required" if older else "application_upgrade_required",
            (
                "The database schema must be upgraded before derived analysis can be read."
                if older
                else "This application build is older than the database schema."
            ),
            status_code=409,
            details={
                "current_schema_version": exc.current_schema_version,
                "required_schema_version": exc.required_schema_version,
                "maintenance": (
                    "schema_migration_required"
                    if older
                    else "application_upgrade_required"
                ),
            },
        ) from exc
    freshness = get_analysis_freshness(
        config,
        from_date=from_date,
        to_date=to_date,
        include_daily=include_daily,
        include_activity=include_activity,
        activity_id=activity_id,
    )
    if freshness["status"] == "stale":
        missing = "daily_snapshot_missing" in freshness["reasons"]
        raise ApiError(
            "analysis_snapshot_missing" if missing else "analysis_snapshot_stale",
            (
                "Persisted analysis snapshots are missing."
                if missing
                else "Persisted analysis snapshots are stale and must be rebuilt."
            ),
            status_code=409,
            details={
                "reason": (
                    "analysis_snapshot_missing" if missing else "analysis_snapshot_stale"
                ),
                "reasons": freshness["reasons"],
                "maintenance": "analysis_rebuild_required",
                "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
                "latest_snapshot_date": freshness["latest_snapshot_date"],
                "requested_date": freshness["requested_date"],
            },
        )
    return freshness


def load_daily_analysis(
    config: Config,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[dict[str, Any]]:
    require_analysis_current(
        config,
        from_date=from_date,
        to_date=to_date,
        include_daily=True,
    )
    predicates = ["1 = 1"]
    params: list[Any] = []
    if from_date is not None:
        predicates.append("date >= ?")
        params.append(from_date.isoformat())
    if to_date is not None:
        predicates.append("date <= ?")
        params.append(to_date.isoformat())
    try:
        with db.connect(config) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT "
                + ", ".join(_DAILY_COLUMNS)
                + " FROM daily_analysis WHERE "
                + " AND ".join(predicates)
                + " ORDER BY date",
                params,
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return []
    return [_daily_row(row) for row in rows]


def activity_dashboard_summary(config: Config, from_date: date, to_date: date) -> dict[str, Any]:
    with db.connect(config) as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS count,
                   COALESCE(SUM(a.distance_m), 0) AS distance_m,
                   COALESCE(SUM(a.duration_s), 0) AS duration_s,
                   COALESCE(SUM(COALESCE(an.trimp, a.exercise_load, a.tss)), 0) AS load
            FROM activities AS a
            LEFT JOIN activity_analysis AS an ON an.activity_id = a.id
            WHERE COALESCE(a.excluded, 0) = 0
              AND a.start_time >= ? AND a.start_time < ?
            """,
            (_utc_boundary(from_date), _utc_boundary(to_date + timedelta(days=1))),
        ).fetchone()
    assert row is not None
    return ensure_json_safe(
        {
            "count": int(row[0]),
            "distance_m": finite_or_none(row[1]) or 0.0,
            "duration_s": finite_or_none(row[2]) or 0.0,
            "load": finite_or_none(row[3]) or 0.0,
        }
    )


def plan_dashboard_summary(config: Config, from_date: date, to_date: date) -> dict[str, Any]:
    with db.connect(config) as conn:
        row = conn.execute(
            """
            SELECT COUNT(*),
                   COALESCE(SUM(target_load), 0),
                   COALESCE(SUM(target_duration_s), 0)
            FROM plan_workouts AS w
            JOIN training_plans AS p ON p.id = w.plan_id
            WHERE w.date >= ? AND w.date <= ? AND p.status = 'active'
            """,
            (from_date.isoformat(), to_date.isoformat()),
        ).fetchone()
    assert row is not None
    return ensure_json_safe(
        {
            "planned_count": int(row[0]),
            "target_load": finite_or_none(row[1]) or 0.0,
            "target_duration_s": finite_or_none(row[2]) or 0.0,
        }
    )


def get_daily_note(config: Config, day: date) -> dict[str, Any] | None:
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT date, mental_state, fatigue, stress, soreness, note, updated_at
            FROM daily_notes WHERE date = ?
            """,
            (day.isoformat(),),
        ).fetchone()
    if row is None:
        return None
    return ensure_json_safe(dict(row))


def get_health_event(config: Config, event_id: int) -> dict[str, Any] | None:
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT id, event_type, start_date, end_date, severity, body_part,
                   title, notes, created_at, updated_at
            FROM health_events WHERE id = ?
            """,
            (event_id,),
        ).fetchone()
    return ensure_json_safe(dict(row)) if row is not None else None


def create_health_event(config: Config, payload: dict[str, Any]) -> dict[str, Any]:
    event_id = db.insert_health_event(config, payload)
    event = get_health_event(config, event_id)
    assert event is not None
    return event


def update_health_event(config: Config, event_id: int, patch: dict[str, Any]) -> dict[str, Any]:
    current = get_health_event(config, event_id)
    if current is None:
        raise ApiError(
            "health_event_not_found",
            "Health event was not found.",
            status_code=404,
            details={"event_id": event_id},
        )
    values = dict(current)
    values.update(patch)
    if values["event_type"] not in {"injury", "illness"}:
        raise ApiError("invalid_health_event", "Unsupported health event type.", status_code=400)
    if values["end_date"] is not None and values["end_date"] < values["start_date"]:
        raise ApiError(
            "invalid_health_event", "Event end date precedes start date.", status_code=400
        )
    if values["severity"] is not None and not 1 <= int(values["severity"]) <= 5:
        raise ApiError("invalid_health_event", "Severity must be between 1 and 5.", status_code=400)
    compared_fields = (
        "event_type",
        "start_date",
        "end_date",
        "severity",
        "body_part",
        "title",
        "notes",
    )
    if all(values[field] == current[field] for field in compared_fields):
        return current
    updated_at = datetime.now().astimezone().isoformat()
    with db.connect(config) as conn:
        conn.execute(
            """
            UPDATE health_events
            SET event_type = ?, start_date = ?, end_date = ?, severity = ?,
                body_part = ?, title = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                values["event_type"],
                values["start_date"],
                values["end_date"],
                values["severity"],
                values["body_part"],
                values["title"],
                values["notes"],
                updated_at,
                event_id,
            ),
        )
        record_local_event(
            conn,
            aggregate_type="health_event",
            aggregate_key=f"health_event:{event_id}",
            event_type="health_event.updated",
            projection_table="health_events",
            projection_key={"id": event_id},
            projection_values={
                "event_type": values["event_type"],
                "start_date": values["start_date"],
                "end_date": values["end_date"],
                "severity": values["severity"],
                "body_part": values["body_part"],
                "title": values["title"],
                "notes": values["notes"],
                "created_at": current["created_at"],
                "updated_at": updated_at,
            },
            details={"changed_fields": sorted(patch)},
            occurred_at=updated_at,
        )
        snapshot_repo.mark_invalidated(
            conn,
            scope="daily",
            from_date=min(str(current["start_date"]), str(values["start_date"])),
            reason="health_event_changed",
        )
        conn.commit()
    event = get_health_event(config, event_id)
    assert event is not None
    return event


def delete_health_event(config: Config, event_id: int) -> None:
    current = get_health_event(config, event_id)
    if current is None:
        raise ApiError(
            "health_event_not_found",
            "Health event was not found.",
            status_code=404,
            details={"event_id": event_id},
        )
    with db.connect(config) as conn:
        cursor = conn.execute("DELETE FROM health_events WHERE id = ?", (event_id,))
        assert cursor.rowcount == 1
        record_local_event(
            conn,
            aggregate_type="health_event",
            aggregate_key=f"health_event:{event_id}",
            event_type="health_event.deleted",
            projection_table="health_events",
            projection_key={"id": event_id},
            projection_operation="delete",
            details={"start_date": current["start_date"], "title": current["title"]},
        )
        snapshot_repo.mark_invalidated(
            conn,
            scope="daily",
            from_date=str(current["start_date"]),
            reason="health_event_changed",
        )
        conn.commit()
