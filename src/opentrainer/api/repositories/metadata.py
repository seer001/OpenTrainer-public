"""Activity type/tag CRUD and DB-derived activity filter options."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Any

from opentrainer.analysis import db
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.common import require_api_schema
from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.config import Config


def _normalise_optional(value: Any) -> Any:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def _activity_type_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return ensure_json_safe(
        {
            "id": int(row["id"]),
            "name": str(row["name"]),
            "sport": row["sport"],
            "color": row["color"],
            "active": bool(row["active"]),
            "sort_order": int(row["sort_order"]),
            "usage_count": int(row["usage_count"]),
            "created_at": str(row["created_at"]),
        }
    )


def _tag_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return ensure_json_safe(
        {
            "id": int(row["id"]),
            "name": str(row["name"]),
            "color": row["color"],
            "active": bool(row["active"]),
            "usage_count": int(row["usage_count"]),
            "created_at": str(row["created_at"]),
        }
    )


def _activity_type_rows(
    conn: sqlite3.Connection,
    *,
    include_archived: bool,
    item_id: int | None = None,
) -> list[sqlite3.Row]:
    predicates: list[str] = []
    params: list[Any] = []
    if not include_archived:
        predicates.append("aty.active = 1")
    if item_id is not None:
        predicates.append("aty.id = ?")
        params.append(item_id)
    return conn.execute(
        """
        SELECT aty.id, aty.name, aty.sport, aty.color, aty.active,
               aty.sort_order, aty.created_at,
               COUNT(ann.activity_id) AS usage_count
        FROM activity_types AS aty
        LEFT JOIN activity_annotations AS ann ON ann.activity_type_id = aty.id
        """
        + (" WHERE " + " AND ".join(predicates) if predicates else "")
        + """
        GROUP BY aty.id, aty.name, aty.sport, aty.color, aty.active,
                 aty.sort_order, aty.created_at
        ORDER BY aty.sort_order, aty.name COLLATE NOCASE, aty.id
        """,
        params,
    ).fetchall()


def _tag_rows(
    conn: sqlite3.Connection,
    *,
    include_archived: bool,
    item_id: int | None = None,
) -> list[sqlite3.Row]:
    predicates: list[str] = []
    params: list[Any] = []
    if not include_archived:
        predicates.append("t.active = 1")
    if item_id is not None:
        predicates.append("t.id = ?")
        params.append(item_id)
    return conn.execute(
        """
        SELECT t.id, t.name, t.color, t.active, t.created_at,
               COUNT(at.activity_id) AS usage_count
        FROM tags AS t
        LEFT JOIN activity_tags AS at ON at.tag_id = t.id
        """
        + (" WHERE " + " AND ".join(predicates) if predicates else "")
        + """
        GROUP BY t.id, t.name, t.color, t.active, t.created_at
        ORDER BY t.name COLLATE NOCASE, t.id
        """,
        params,
    ).fetchall()


def list_activity_types(config: Config, *, include_archived: bool = False) -> dict[str, Any]:
    require_api_schema(config)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        rows = _activity_type_rows(conn, include_archived=include_archived)
    return ensure_json_safe({"items": [_activity_type_from_row(row) for row in rows]})


def get_activity_type(config: Config, item_id: int) -> dict[str, Any]:
    require_api_schema(config)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        rows = _activity_type_rows(conn, include_archived=True, item_id=item_id)
    if not rows:
        raise ApiError(
            "activity_type_not_found",
            "Activity type was not found.",
            status_code=404,
            details={"activity_type_id": item_id},
        )
    return _activity_type_from_row(rows[0])


def _activity_type_projection(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": row["name"],
        "sport": row["sport"],
        "color": row["color"],
        "active": int(bool(row["active"])),
        "sort_order": row["sort_order"],
        "created_at": row["created_at"],
    }


def create_activity_type(config: Config, payload: dict[str, Any]) -> dict[str, Any]:
    require_api_schema(config)
    now = datetime.now(UTC).isoformat()
    conn = db.open_connection(config)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.execute(
                """
                INSERT INTO activity_types (
                    name, sport, color, active, sort_order, created_at
                ) VALUES (?, ?, ?, 1, ?, ?)
                """,
                (
                    payload["name"].strip(),
                    _normalise_optional(payload.get("sport")),
                    _normalise_optional(payload.get("color")),
                    int(payload.get("sort_order", 0)),
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(
                "activity_type_conflict",
                "Activity type name already exists.",
                status_code=409,
            ) from exc
        assert cursor.lastrowid is not None
        item_id = int(cursor.lastrowid)
        resource = {
            "id": item_id,
            "name": payload["name"].strip(),
            "sport": _normalise_optional(payload.get("sport")),
            "color": _normalise_optional(payload.get("color")),
            "active": True,
            "sort_order": int(payload.get("sort_order", 0)),
            "created_at": now,
        }
        record_local_event(
            conn,
            aggregate_type="activity_type",
            aggregate_key=f"activity_type:{item_id}",
            event_type="activity_type.created",
            projection_table="activity_types",
            projection_key={"id": item_id},
            projection_values=_activity_type_projection(resource),
            details={"source": "metadata_api"},
            occurred_at=now,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_activity_type(config, item_id)


def patch_activity_type(
    config: Config,
    item_id: int,
    patch: dict[str, Any],
) -> dict[str, Any]:
    require_api_schema(config)
    now = datetime.now(UTC).isoformat()
    conn = db.open_connection(config)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")
        current_rows = _activity_type_rows(conn, include_archived=True, item_id=item_id)
        if not current_rows:
            raise ApiError(
                "activity_type_not_found",
                "Activity type was not found.",
                status_code=404,
                details={"activity_type_id": item_id},
            )
        current = _activity_type_from_row(current_rows[0])
        values = {
            "name": current["name"],
            "sport": current["sport"],
            "color": current["color"],
            "active": current["active"],
            "sort_order": current["sort_order"],
            "created_at": current["created_at"],
        }
        for key, value in patch.items():
            values[key] = _normalise_optional(value) if key in {"sport", "color"} else value
        try:
            conn.execute(
                """
                UPDATE activity_types
                SET name = ?, sport = ?, color = ?, active = ?, sort_order = ?
                WHERE id = ?
                """,
                (
                    values["name"],
                    values["sport"],
                    values["color"],
                    int(bool(values["active"])),
                    int(values["sort_order"]),
                    item_id,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(
                "activity_type_conflict",
                "Activity type name already exists.",
                status_code=409,
            ) from exc
        event_type = "activity_type.updated"
        if current["active"] and values["active"] is False:
            event_type = "activity_type.archived"
        elif not current["active"] and values["active"] is True:
            event_type = "activity_type.reactivated"
        record_local_event(
            conn,
            aggregate_type="activity_type",
            aggregate_key=f"activity_type:{item_id}",
            event_type=event_type,
            projection_table="activity_types",
            projection_key={"id": item_id},
            projection_values=_activity_type_projection(values),
            details={"changed_fields": sorted(patch)},
            occurred_at=now,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_activity_type(config, item_id)


def delete_activity_type(config: Config, item_id: int) -> dict[str, Any]:
    require_api_schema(config)
    now = datetime.now(UTC).isoformat()
    conn = db.open_connection(config)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")
        current_rows = _activity_type_rows(conn, include_archived=True, item_id=item_id)
        if not current_rows:
            raise ApiError(
                "activity_type_not_found",
                "Activity type was not found.",
                status_code=404,
                details={"activity_type_id": item_id},
            )
        current = _activity_type_from_row(current_rows[0])
        usage_count = int(current["usage_count"])
        if usage_count:
            conn.execute("UPDATE activity_types SET active = 0 WHERE id = ?", (item_id,))
            current["active"] = False
            disposition = "archived"
            record_local_event(
                conn,
                aggregate_type="activity_type",
                aggregate_key=f"activity_type:{item_id}",
                event_type="activity_type.archived",
                projection_table="activity_types",
                projection_key={"id": item_id},
                projection_values=_activity_type_projection(current),
                details={"usage_count": usage_count, "reason": "referenced"},
                occurred_at=now,
            )
        else:
            conn.execute("DELETE FROM activity_types WHERE id = ?", (item_id,))
            disposition = "deleted"
            record_local_event(
                conn,
                aggregate_type="activity_type",
                aggregate_key=f"activity_type:{item_id}",
                event_type="activity_type.deleted",
                projection_table="activity_types",
                projection_key={"id": item_id},
                projection_operation="delete",
                details={"usage_count": 0},
                occurred_at=now,
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return ensure_json_safe(
        {
            "id": item_id,
            "disposition": disposition,
            "active": False if disposition == "archived" else None,
            "usage_count": usage_count,
        }
    )


def list_tags(config: Config, *, include_archived: bool = False) -> dict[str, Any]:
    require_api_schema(config)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        rows = _tag_rows(conn, include_archived=include_archived)
    return ensure_json_safe({"items": [_tag_from_row(row) for row in rows]})


def get_tag(config: Config, item_id: int) -> dict[str, Any]:
    require_api_schema(config)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        rows = _tag_rows(conn, include_archived=True, item_id=item_id)
    if not rows:
        raise ApiError(
            "tag_not_found",
            "Tag was not found.",
            status_code=404,
            details={"tag_id": item_id},
        )
    return _tag_from_row(rows[0])


def _tag_projection(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": row["name"],
        "color": row["color"],
        "active": int(bool(row["active"])),
        "created_at": row["created_at"],
    }


def create_tag(config: Config, payload: dict[str, Any]) -> dict[str, Any]:
    require_api_schema(config)
    now = datetime.now(UTC).isoformat()
    conn = db.open_connection(config)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.execute(
                "INSERT INTO tags (name, color, active, created_at) VALUES (?, ?, 1, ?)",
                (
                    payload["name"].strip(),
                    _normalise_optional(payload.get("color")),
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(
                "tag_conflict",
                "Tag name already exists.",
                status_code=409,
            ) from exc
        assert cursor.lastrowid is not None
        item_id = int(cursor.lastrowid)
        resource = {
            "id": item_id,
            "name": payload["name"].strip(),
            "color": _normalise_optional(payload.get("color")),
            "active": True,
            "created_at": now,
        }
        record_local_event(
            conn,
            aggregate_type="tag",
            aggregate_key=f"tag:{item_id}",
            event_type="tag.created",
            projection_table="tags",
            projection_key={"id": item_id},
            projection_values=_tag_projection(resource),
            details={"source": "metadata_api"},
            occurred_at=now,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_tag(config, item_id)


def patch_tag(config: Config, item_id: int, patch: dict[str, Any]) -> dict[str, Any]:
    require_api_schema(config)
    now = datetime.now(UTC).isoformat()
    conn = db.open_connection(config)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")
        current_rows = _tag_rows(conn, include_archived=True, item_id=item_id)
        if not current_rows:
            raise ApiError(
                "tag_not_found",
                "Tag was not found.",
                status_code=404,
                details={"tag_id": item_id},
            )
        current = _tag_from_row(current_rows[0])
        values = {
            "name": current["name"],
            "color": current["color"],
            "active": current["active"],
            "created_at": current["created_at"],
        }
        for key, value in patch.items():
            values[key] = _normalise_optional(value) if key == "color" else value
        try:
            conn.execute(
                "UPDATE tags SET name = ?, color = ?, active = ? WHERE id = ?",
                (
                    values["name"],
                    values["color"],
                    int(bool(values["active"])),
                    item_id,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(
                "tag_conflict",
                "Tag name already exists.",
                status_code=409,
            ) from exc
        event_type = "tag.updated"
        if current["active"] and values["active"] is False:
            event_type = "tag.archived"
        elif not current["active"] and values["active"] is True:
            event_type = "tag.reactivated"
        record_local_event(
            conn,
            aggregate_type="tag",
            aggregate_key=f"tag:{item_id}",
            event_type=event_type,
            projection_table="tags",
            projection_key={"id": item_id},
            projection_values=_tag_projection(values),
            details={"changed_fields": sorted(patch)},
            occurred_at=now,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_tag(config, item_id)


def delete_tag(config: Config, item_id: int) -> dict[str, Any]:
    require_api_schema(config)
    now = datetime.now(UTC).isoformat()
    conn = db.open_connection(config)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN IMMEDIATE")
        current_rows = _tag_rows(conn, include_archived=True, item_id=item_id)
        if not current_rows:
            raise ApiError(
                "tag_not_found",
                "Tag was not found.",
                status_code=404,
                details={"tag_id": item_id},
            )
        current = _tag_from_row(current_rows[0])
        usage_count = int(current["usage_count"])
        if usage_count:
            conn.execute("UPDATE tags SET active = 0 WHERE id = ?", (item_id,))
            current["active"] = False
            disposition = "archived"
            record_local_event(
                conn,
                aggregate_type="tag",
                aggregate_key=f"tag:{item_id}",
                event_type="tag.archived",
                projection_table="tags",
                projection_key={"id": item_id},
                projection_values=_tag_projection(current),
                details={"usage_count": usage_count, "reason": "referenced"},
                occurred_at=now,
            )
        else:
            conn.execute("DELETE FROM tags WHERE id = ?", (item_id,))
            disposition = "deleted"
            record_local_event(
                conn,
                aggregate_type="tag",
                aggregate_key=f"tag:{item_id}",
                event_type="tag.deleted",
                projection_table="tags",
                projection_key={"id": item_id},
                projection_operation="delete",
                details={"usage_count": 0},
                occurred_at=now,
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return ensure_json_safe(
        {
            "id": item_id,
            "disposition": disposition,
            "active": False if disposition == "archived" else None,
            "usage_count": usage_count,
        }
    )


def activity_filter_options(config: Config) -> dict[str, Any]:
    """Return only DB-derived choices; no sport enum is embedded in the API."""

    require_api_schema(config)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        sports = [
            str(row[0])
            for row in conn.execute(
                """
                SELECT sport
                FROM (
                    SELECT sport FROM activities
                    UNION
                    SELECT sport FROM activity_types
                    UNION
                    SELECT sport FROM equipment_category_sports
                    UNION
                    SELECT sport FROM equipment_defaults
                )
                WHERE sport IS NOT NULL AND trim(sport) <> ''
                ORDER BY sport COLLATE NOCASE
                """
            ).fetchall()
        ]
        activity_types = [
            _activity_type_from_row(row)
            for row in _activity_type_rows(conn, include_archived=False)
        ]
        tags = [_tag_from_row(row) for row in _tag_rows(conn, include_archived=False)]
        equipment = [
            {
                "id": int(row["id"]),
                "name": str(row["name"]),
                "category": str(row["category"]),
                "brand": row["brand"],
                "selection_mode": row["selection_mode"],
            }
            for row in conn.execute(
                """
                SELECT ei.id, ei.name, ec.name AS category, ei.brand,
                       ec.selection_mode
                FROM equipment_items AS ei
                JOIN equipment_categories AS ec ON ec.id = ei.category_id
                WHERE ei.active = 1
                ORDER BY ec.name COLLATE NOCASE, ei.name COLLATE NOCASE, ei.id
                """
            ).fetchall()
        ]
    return ensure_json_safe(
        {
            "sports": sports,
            "activity_types": activity_types,
            "tags": tags,
            "equipment": equipment,
        }
    )
