"""Validated preferences, dashboard layout, and saved-view repositories."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from opentrainer.analysis import db
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.common import require_api_schema
from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.config import Config
from opentrainer.db import analysis_snapshots as snapshot_repo
from opentrainer.db import preferences

PREFERENCE_MODELS: dict[str, type[preferences.PreferenceModel]] = {
    "display": preferences.DisplayPreferences,
    "analysis": preferences.AnalysisPreferences,
    "navigation": preferences.NavigationPreferences,
    "backup": preferences.BackupPreferences,
}


def _validation_error(exc: ValidationError) -> ApiError:
    return ApiError(
        "validation_error",
        "Preference validation failed.",
        status_code=422,
        details=ensure_json_safe({"errors": exc.errors(include_url=False)}),
    )


def get_preference(config: Config, key: str) -> dict[str, Any]:
    require_api_schema(config)
    model_type = PREFERENCE_MODELS.get(key)
    if model_type is None:
        raise ApiError("invalid_preference_key", "Unsupported preference key.", status_code=400)
    with db.connect(config) as conn:
        row = conn.execute(
            "SELECT value_json FROM app_preferences WHERE key = ?", (key,)
        ).fetchone()
    if row is None:
        return ensure_json_safe(
            {"key": key, "value": model_type().model_dump(mode="json"), "reasons": []}
        )
    value, reasons = preferences.parse_preference_json(  # type: ignore[arg-type]
        row[0], model_type
    )
    return ensure_json_safe(
        {"key": key, "value": value.model_dump(mode="json"), "reasons": reasons}
    )


def put_preference(config: Config, key: str, payload: dict[str, Any]) -> dict[str, Any]:
    require_api_schema(config)
    model_type = PREFERENCE_MODELS.get(key)
    if model_type is None:
        raise ApiError("invalid_preference_key", "Unsupported preference key.", status_code=400)
    try:
        value = model_type.model_validate(payload)
        value_json = preferences.canonical_json(value)
    except ValidationError as exc:
        raise _validation_error(exc) from exc
    except (TypeError, ValueError) as exc:
        raise ApiError(
            "validation_error", "Preference JSON is not valid.", status_code=422
        ) from exc
    now = datetime.now().astimezone().isoformat()
    with db.connect(config) as conn:
        existing = conn.execute(
            "SELECT value_json FROM app_preferences WHERE key = ?", (key,)
        ).fetchone()
        if existing is not None and str(existing[0]) == value_json:
            return ensure_json_safe(
                {"key": key, "value": value.model_dump(mode="json"), "reasons": []}
            )
        conn.execute(
            """
            INSERT INTO app_preferences (key, value_json, schema_version, updated_at)
            VALUES (?, ?, 1, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json,
                                          schema_version = 1,
                                          updated_at = excluded.updated_at
            """,
            (key, value_json, now),
        )
        record_local_event(
            conn,
            aggregate_type="preference",
            aggregate_key=f"preference:{key}",
            event_type="preference.created" if existing is None else "preference.updated",
            projection_table="app_preferences",
            projection_key={"key": key},
            projection_values={
                "value_json": value_json,
                "schema_version": 1,
                "updated_at": now,
            },
            details={"invalidates_analysis": PREFERENCE_MODELS[key].invalidates_analysis},
            occurred_at=now,
        )
        if PREFERENCE_MODELS[key].invalidates_analysis:
            snapshot_repo.mark_invalidated(
                conn,
                scope="all",
                reason="analysis_preference_changed",
            )
        conn.commit()
    return ensure_json_safe({"key": key, "value": value.model_dump(mode="json"), "reasons": []})


def get_layout(config: Config) -> dict[str, Any]:
    require_api_schema(config)
    with db.connect(config) as conn:
        row = conn.execute("SELECT layout_json FROM dashboard_layouts WHERE id = 1").fetchone()
    if row is None:
        layout = preferences.DashboardLayout()
    else:
        try:
            layout = preferences.DashboardLayout.model_validate(json.loads(row[0]))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ApiError(
                "invalid_layout", "Stored dashboard layout is invalid.", status_code=500
            ) from exc
    return ensure_json_safe(layout.model_dump(mode="json"))


def put_layout(config: Config, payload: dict[str, Any]) -> dict[str, Any]:
    require_api_schema(config)
    try:
        layout = preferences.DashboardLayout.model_validate(payload)
        value_json = preferences.canonical_json(layout)
    except ValidationError as exc:
        raise _validation_error(exc) from exc
    now = datetime.now().astimezone().isoformat()
    with db.connect(config) as conn:
        existing = conn.execute(
            "SELECT layout_json FROM dashboard_layouts WHERE id = 1"
        ).fetchone()
        if existing is not None and str(existing[0]) == value_json:
            return ensure_json_safe(layout.model_dump(mode="json"))
        conn.execute(
            """
            INSERT INTO dashboard_layouts (id, layout_json, schema_version, updated_at)
            VALUES (1, ?, 1, ?)
            ON CONFLICT(id) DO UPDATE SET layout_json = excluded.layout_json,
                                          schema_version = 1,
                                          updated_at = excluded.updated_at
            """,
            (value_json, now),
        )
        record_local_event(
            conn,
            aggregate_type="dashboard_layout",
            aggregate_key="dashboard_layout:1",
            event_type=(
                "dashboard_layout.created"
                if existing is None
                else "dashboard_layout.updated"
            ),
            projection_table="dashboard_layouts",
            projection_key={"id": 1},
            projection_values={
                "layout_json": value_json,
                "schema_version": 1,
                "updated_at": now,
            },
            details={"source": "settings_api"},
            occurred_at=now,
        )
        conn.commit()
    return ensure_json_safe(layout.model_dump(mode="json"))


def _view_row(row: sqlite3.Row) -> dict[str, Any]:
    try:
        config = json.loads(row["config_json"])
    except (TypeError, json.JSONDecodeError):
        config = {}
    if row["view_type"] == "activities" and isinstance(config, dict):
        try:
            validated_config = preferences.ActivitySavedView.model_validate(config)
        except ValidationError:
            # Keep an old/invalid row inspectable; new writes are validated by
            # _validate_view_config and therefore cannot create this branch.
            validated_config = None
        if validated_config is not None:
            config = validated_config.model_dump(mode="json", by_alias=True, exclude_none=True)
    return ensure_json_safe(
        {
            "id": int(row["id"]),
            "view_type": row["view_type"],
            "name": row["name"],
            "config": config,
            "schema_version": int(row["schema_version"]),
            "is_default": bool(row["is_default"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    )


def _validate_view_config(view_type: str, payload: dict[str, Any]) -> str:
    if view_type not in {"activities", "report"}:
        raise ApiError("invalid_view_type", "Unsupported saved view type.", status_code=400)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Saved view config must be an object.", status_code=422)
    if view_type == "activities":
        try:
            value = preferences.ActivitySavedView.model_validate(payload)
            return preferences.canonical_json(value)
        except ValidationError as exc:
            raise _validation_error(exc) from exc
    try:
        return preferences.canonical_json(payload)
    except (TypeError, ValueError) as exc:
        raise ApiError(
            "validation_error", "Saved view JSON is not valid.", status_code=422
        ) from exc


def _saved_view_db_row(
    conn: sqlite3.Connection,
    view_id: int,
) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM saved_views WHERE id = ?", (view_id,)).fetchone()


def _saved_view_projection(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "view_type": str(row["view_type"]),
        "name": str(row["name"]),
        "config_json": str(row["config_json"]),
        "schema_version": int(row["schema_version"]),
        "is_default": int(row["is_default"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _record_saved_view_upsert(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
    *,
    event_type: str,
    details: dict[str, Any],
    occurred_at: str,
) -> None:
    view_id = int(row["id"])
    record_local_event(
        conn,
        aggregate_type="saved_view",
        aggregate_key=f"saved_view:{view_id}",
        event_type=event_type,
        projection_table="saved_views",
        projection_key={"id": view_id},
        projection_values=_saved_view_projection(row),
        details=details,
        occurred_at=occurred_at,
    )


def _clear_saved_view_defaults(
    conn: sqlite3.Connection,
    *,
    view_type: str,
    now: str,
    exclude_id: int | None = None,
) -> None:
    predicates = ["view_type = ?", "is_default = 1"]
    params: list[Any] = [view_type]
    if exclude_id is not None:
        predicates.append("id <> ?")
        params.append(exclude_id)
    rows = conn.execute(
        "SELECT id FROM saved_views WHERE " + " AND ".join(predicates),
        params,
    ).fetchall()
    for row in rows:
        cleared_id = int(row["id"])
        conn.execute(
            "UPDATE saved_views SET is_default = 0, updated_at = ? WHERE id = ?",
            (now, cleared_id),
        )
        cleared = _saved_view_db_row(conn, cleared_id)
        assert cleared is not None
        _record_saved_view_upsert(
            conn,
            cleared,
            event_type="saved_view.default_cleared",
            details={"replaced_by": exclude_id},
            occurred_at=now,
        )


def list_saved_views(config: Config) -> dict[str, Any]:
    require_api_schema(config)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM saved_views ORDER BY view_type, is_default DESC, name COLLATE NOCASE"
        ).fetchall()
    return ensure_json_safe({"items": [_view_row(row) for row in rows]})


def create_saved_view(config: Config, payload: dict[str, Any]) -> dict[str, Any]:
    require_api_schema(config)
    config_json = _validate_view_config(payload["view_type"], payload["config"])
    now = datetime.now().astimezone().isoformat()
    conn = db.open_connection(config)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")
        if payload.get("is_default"):
            _clear_saved_view_defaults(
                conn,
                view_type=payload["view_type"],
                now=now,
            )
        try:
            cursor = conn.execute(
                """
                INSERT INTO saved_views (
                    view_type, name, config_json, schema_version, is_default,
                    created_at, updated_at
                ) VALUES (?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    payload["view_type"],
                    payload["name"],
                    config_json,
                    int(bool(payload.get("is_default"))),
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(
                "saved_view_conflict", "Saved view name already exists.", status_code=409
            ) from exc
        assert cursor.lastrowid is not None
        view_id = int(cursor.lastrowid)
        row = _saved_view_db_row(conn, view_id)
        assert row is not None
        _record_saved_view_upsert(
            conn,
            row,
            event_type="saved_view.created",
            details={"source": "settings_api"},
            occurred_at=now,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_saved_view(config, view_id)


def get_saved_view(config: Config, view_id: int) -> dict[str, Any]:
    require_api_schema(config)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM saved_views WHERE id = ?", (view_id,)).fetchone()
    if row is None:
        raise ApiError("saved_view_not_found", "Saved view was not found.", status_code=404)
    return _view_row(row)


def patch_saved_view(config: Config, view_id: int, patch: dict[str, Any]) -> dict[str, Any]:
    require_api_schema(config)
    current = get_saved_view(config, view_id)
    values = dict(current)
    values.update({key: value for key, value in patch.items() if value is not None})
    config_json = _validate_view_config(values["view_type"], values["config"])
    now = datetime.now().astimezone().isoformat()
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN IMMEDIATE")
        if values.get("is_default"):
            _clear_saved_view_defaults(
                conn,
                view_type=values["view_type"],
                now=now,
                exclude_id=view_id,
            )
        try:
            conn.execute(
                "UPDATE saved_views SET name = ?, config_json = ?, is_default = ?, "
                "updated_at = ? WHERE id = ?",
                (values["name"], config_json, int(bool(values["is_default"])), now, view_id),
            )
            row = _saved_view_db_row(conn, view_id)
            assert row is not None
            _record_saved_view_upsert(
                conn,
                row,
                event_type="saved_view.updated",
                details={"changed_fields": sorted(patch)},
                occurred_at=now,
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise ApiError(
                "saved_view_conflict", "Saved view name already exists.", status_code=409
            ) from exc
    return get_saved_view(config, view_id)


def delete_saved_view(config: Config, view_id: int) -> None:
    require_api_schema(config)
    now = datetime.now().astimezone().isoformat()
    conn = db.open_connection(config)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = _saved_view_db_row(conn, view_id)
        if row is None:
            raise ApiError(
                "saved_view_not_found",
                "Saved view was not found.",
                status_code=404,
            )
        conn.execute("DELETE FROM saved_views WHERE id = ?", (view_id,))
        record_local_event(
            conn,
            aggregate_type="saved_view",
            aggregate_key=f"saved_view:{view_id}",
            event_type="saved_view.deleted",
            projection_table="saved_views",
            projection_key={"id": view_id},
            projection_operation="delete",
            details={"view_type": row["view_type"], "name": row["name"]},
            occurred_at=now,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def rename_saved_view(config: Config, view_id: int, name: str) -> dict[str, Any]:
    return patch_saved_view(config, view_id, {"name": name})


def update_saved_view(
    config: Config,
    view_id: int,
    view_config: dict[str, Any],
) -> dict[str, Any]:
    return patch_saved_view(config, view_id, {"config": view_config})


def duplicate_saved_view(
    config: Config,
    view_id: int,
    *,
    name: str,
    is_default: bool,
) -> dict[str, Any]:
    current = get_saved_view(config, view_id)
    return create_saved_view(
        config,
        {
            "view_type": current["view_type"],
            "name": name,
            "config": current["config"],
            "is_default": is_default,
        },
    )


def set_default_saved_view(config: Config, view_id: int) -> dict[str, Any]:
    return patch_saved_view(config, view_id, {"is_default": True})
