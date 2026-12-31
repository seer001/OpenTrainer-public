"""Equipment CRUD repositories with explicit local transactions."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from opentrainer.analysis import db
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.config import Config


def _item_rows(config: Config, item_id: int | None = None) -> list[dict[str, Any]]:
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        predicates: list[str] = []
        params: list[Any] = []
        if item_id is not None:
            predicates.append("ei.id = ?")
            params.append(item_id)
        rows = conn.execute(
            """
            SELECT ei.id, ei.category_id, ec.name AS category, ei.name, ei.brand,
                   ei.active, ei.initial_distance_m, ei.max_distance_m,
                   ei.max_duration_s, ei.purchased_at, ei.retired_at, ei.notes,
                   COALESCE(SUM(CASE WHEN COALESCE(a.excluded, 0) = 0
                                     THEN COALESCE(a.distance_m, 0) ELSE 0 END), 0)
                       AS activity_distance_m,
                   COALESCE(SUM(CASE WHEN COALESCE(a.excluded, 0) = 0
                                     THEN COALESCE(a.duration_s, 0) ELSE 0 END), 0)
                       AS activity_duration_s
            FROM equipment_items AS ei
            JOIN equipment_categories AS ec ON ec.id = ei.category_id
            LEFT JOIN activity_equipment AS ae ON ae.equipment_id = ei.id
            LEFT JOIN activities AS a ON a.id = ae.activity_id
            """
            + (" WHERE " + " AND ".join(predicates) if predicates else "")
            + """
            GROUP BY ei.id, ei.category_id, ec.name, ei.name, ei.brand,
                     ei.active, ei.initial_distance_m, ei.max_distance_m,
                     ei.max_duration_s, ei.purchased_at, ei.retired_at, ei.notes
            ORDER BY ei.id
            """,
            params,
        ).fetchall()
        defaults_rows = conn.execute(
            "SELECT equipment_id, sport FROM equipment_defaults ORDER BY sport"
        ).fetchall()
    defaults: dict[int, list[str]] = {}
    for default in defaults_rows:
        defaults.setdefault(int(default[0]), []).append(str(default[1]))
    result: list[dict[str, Any]] = []
    for row in rows:
        initial_distance = float(row["initial_distance_m"] or 0)
        activity_distance = float(row["activity_distance_m"] or 0)
        activity_duration = float(row["activity_duration_s"] or 0)
        result.append(
            {
                **dict(row),
                "active": bool(row["active"]),
                "initial_distance_m": initial_distance,
                "activity_distance_m": activity_distance,
                "total_distance_m": initial_distance + activity_distance,
                "activity_duration_s": activity_duration,
                "total_duration_s": activity_duration,
                "default_sports": defaults.get(int(row["id"]), []),
            }
        )
    return ensure_json_safe(result)


def _item_row(config: Config, item_id: int) -> dict[str, Any] | None:
    rows = _item_rows(config, item_id)
    return rows[0] if rows else None


def list_items(config: Config) -> dict[str, Any]:
    return ensure_json_safe({"items": _item_rows(config)})


def list_categories(config: Config) -> dict[str, Any]:
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        categories = conn.execute(
            "SELECT id, name, selection_mode FROM equipment_categories ORDER BY name COLLATE NOCASE"
        ).fetchall()
    items_by_category: dict[int, list[dict[str, Any]]] = {}
    for item in _item_rows(config):
        items_by_category.setdefault(int(item["category_id"]), []).append(item)
    result = [
        {
            "id": int(category["id"]),
            "name": category["name"],
            "selection_mode": category["selection_mode"],
            "sports": [],
            "items": items_by_category.get(int(category["id"]), []),
        }
        for category in categories
    ]
    # The category-to-sport relation is a many-row table; rebuild the sports list
    # without exposing any SQL identifiers in the response.
    with db.connect(config) as conn:
        sports = conn.execute(
            "SELECT category_id, sport FROM equipment_category_sports ORDER BY sport"
        ).fetchall()
    by_category: dict[int, list[str]] = {}
    for category_id, sport in sports:
        by_category.setdefault(int(category_id), []).append(str(sport))
    for category in result:
        category["sports"] = by_category.get(category["id"], [])
    return ensure_json_safe({"items": result})


def _record_category_event(
    conn: sqlite3.Connection,
    category_id: int,
    *,
    event_type: str,
    now: str,
    details: dict[str, Any],
) -> None:
    row = conn.execute(
        "SELECT name, selection_mode, created_at "
        "FROM equipment_categories WHERE id = ?",
        (category_id,),
    ).fetchone()
    assert row is not None
    record_local_event(
        conn,
        aggregate_type="equipment_category",
        aggregate_key=f"equipment_category:{category_id}",
        event_type=event_type,
        projection_table="equipment_categories",
        projection_key={"id": category_id},
        projection_values={
            "name": row[0],
            "selection_mode": row[1],
            "created_at": row[2],
        },
        details=details,
        occurred_at=now,
    )


def _record_item_event(
    conn: sqlite3.Connection,
    item_id: int,
    *,
    event_type: str,
    now: str,
    details: dict[str, Any],
) -> None:
    columns = (
        "category_id",
        "name",
        "brand",
        "active",
        "initial_distance_m",
        "max_distance_m",
        "max_duration_s",
        "purchased_at",
        "retired_at",
        "notes",
        "created_at",
        "updated_at",
    )
    row = conn.execute(
        "SELECT " + ", ".join(columns) + " FROM equipment_items WHERE id = ?",
        (item_id,),
    ).fetchone()
    assert row is not None
    record_local_event(
        conn,
        aggregate_type="equipment_item",
        aggregate_key=f"equipment_item:{item_id}",
        event_type=event_type,
        projection_table="equipment_items",
        projection_key={"id": item_id},
        projection_values=dict(zip(columns, row, strict=True)),
        details=details,
        occurred_at=now,
    )


def _record_equipment_relation(
    conn: sqlite3.Connection,
    *,
    aggregate_key: str,
    event_type: str,
    table: str,
    key: dict[str, Any],
    values: dict[str, Any] | None,
    operation: str,
    now: str,
) -> None:
    record_local_event(
        conn,
        aggregate_type="equipment",
        aggregate_key=aggregate_key,
        event_type=event_type,
        projection_table=table,
        projection_key=key,
        projection_values=values,
        projection_operation=operation,
        occurred_at=now,
    )


def create_category(config: Config, payload: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now().astimezone().isoformat()
    conn = db.open_connection(config)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            cursor = conn.execute(
                "INSERT INTO equipment_categories "
                "(name, selection_mode, created_at) VALUES (?, ?, ?)",
                (payload["name"], payload["selection_mode"], now),
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(
                "equipment_conflict", "Equipment category already exists.", status_code=409
            ) from exc
        assert cursor.lastrowid is not None
        category_id = int(cursor.lastrowid)
        conn.executemany(
            "INSERT INTO equipment_category_sports (category_id, sport) VALUES (?, ?)",
            [(category_id, sport) for sport in payload.get("sports", [])],
        )
        _record_category_event(
            conn,
            category_id,
            event_type="equipment_category.created",
            now=now,
            details={"source": "equipment_api"},
        )
        for sport in payload.get("sports", []):
            _record_equipment_relation(
                conn,
                aggregate_key=f"equipment_category:{category_id}:sport:{sport}",
                event_type="equipment_category.sport_added",
                table="equipment_category_sports",
                key={"category_id": category_id, "sport": sport},
                values=None,
                operation="upsert",
                now=now,
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    categories = list_categories(config)["items"]
    return next(category for category in categories if category["id"] == category_id)


def create_item(config: Config, payload: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now().astimezone().isoformat()
    conn = db.open_connection(config)
    try:
        conn.execute("BEGIN IMMEDIATE")
        if (
            conn.execute(
                "SELECT 1 FROM equipment_categories WHERE id = ?", (payload["category_id"],)
            ).fetchone()
            is None
        ):
            raise ApiError(
                "category_not_found", "Equipment category was not found.", status_code=404
            )
        try:
            cursor = conn.execute(
                """
                INSERT INTO equipment_items (
                    category_id, name, brand, initial_distance_m, max_distance_m,
                    max_duration_s, purchased_at, notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload["category_id"],
                    payload["name"],
                    payload.get("brand"),
                    payload.get("initial_distance_m", 0.0),
                    payload.get("max_distance_m"),
                    payload.get("max_duration_s"),
                    payload.get("purchased_at"),
                    payload.get("notes"),
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ApiError(
                "equipment_conflict", "Equipment item already exists.", status_code=409
            ) from exc
        assert cursor.lastrowid is not None
        item_id = int(cursor.lastrowid)
        default_sports = sorted({str(sport) for sport in payload.get("default_sports", [])})
        conn.executemany(
            "INSERT INTO equipment_defaults "
            "(category_id, sport, equipment_id) VALUES (?, ?, ?)",
            [(payload["category_id"], sport, item_id) for sport in default_sports],
        )
        _record_item_event(
            conn,
            item_id,
            event_type="equipment_item.created",
            now=now,
            details={"source": "equipment_api"},
        )
        for sport in default_sports:
            _record_equipment_relation(
                conn,
                aggregate_key=f"equipment_default:{payload['category_id']}:{sport}",
                event_type="equipment_default.set",
                table="equipment_defaults",
                key={"category_id": payload["category_id"], "sport": sport},
                values={"equipment_id": item_id},
                operation="upsert",
                now=now,
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    item = _item_row(config, item_id)
    assert item is not None
    return item


def patch_category(config: Config, category_id: int, patch: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now().astimezone().isoformat()
    conn = db.open_connection(config)
    try:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute(
            "SELECT name, selection_mode FROM equipment_categories WHERE id = ?",
            (category_id,),
        ).fetchone()
        if current is None:
            raise ApiError(
                "equipment_category_not_found",
                "Equipment category was not found.",
                status_code=404,
            )
        values = {
            "name": current[0],
            "selection_mode": current[1],
        }
        old_sports = {
            str(row[0])
            for row in conn.execute(
                "SELECT sport FROM equipment_category_sports WHERE category_id = ?",
                (category_id,),
            ).fetchall()
        }
        values.update({key: patch[key] for key in values if key in patch})
        if values["selection_mode"] == "single":
            conflict = conn.execute(
                """
                SELECT ae.activity_id
                FROM activity_equipment AS ae
                JOIN equipment_items AS ei ON ei.id = ae.equipment_id
                WHERE ei.category_id = ?
                GROUP BY ae.activity_id
                HAVING COUNT(DISTINCT ae.equipment_id) > 1
                LIMIT 1
                """,
                (category_id,),
            ).fetchone()
            if conflict is not None:
                raise ApiError(
                    "equipment_selection_conflict",
                    "A single-selection category has activities linked to multiple items.",
                    status_code=409,
                    details={"category_id": category_id, "activity_id": int(conflict[0])},
                )
        try:
            conn.execute(
                "UPDATE equipment_categories SET name = ?, selection_mode = ? WHERE id = ?",
                (values["name"], values["selection_mode"], category_id),
            )
            if "sports" in patch:
                conn.execute(
                    "DELETE FROM equipment_category_sports WHERE category_id = ?",
                    (category_id,),
                )
                conn.executemany(
                    "INSERT INTO equipment_category_sports (category_id, sport) VALUES (?, ?)",
                    [(category_id, sport) for sport in patch["sports"]],
                )
            _record_category_event(
                conn,
                category_id,
                event_type="equipment_category.updated",
                now=now,
                details={"changed_fields": sorted(patch)},
            )
            if "sports" in patch:
                new_sports = {str(sport) for sport in patch["sports"]}
                for sport in sorted(old_sports - new_sports):
                    _record_equipment_relation(
                        conn,
                        aggregate_key=f"equipment_category:{category_id}:sport:{sport}",
                        event_type="equipment_category.sport_removed",
                        table="equipment_category_sports",
                        key={"category_id": category_id, "sport": sport},
                        values=None,
                        operation="delete",
                        now=now,
                    )
                for sport in sorted(new_sports - old_sports):
                    _record_equipment_relation(
                        conn,
                        aggregate_key=f"equipment_category:{category_id}:sport:{sport}",
                        event_type="equipment_category.sport_added",
                        table="equipment_category_sports",
                        key={"category_id": category_id, "sport": sport},
                        values=None,
                        operation="upsert",
                        now=now,
                    )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ApiError(
                "equipment_conflict", "Equipment category already exists.", status_code=409
            ) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    categories = list_categories(config)["items"]
    return next(category for category in categories if category["id"] == category_id)


def patch_item(config: Config, item_id: int, patch: dict[str, Any]) -> dict[str, Any]:
    current = _item_row(config, item_id)
    if current is None:
        raise ApiError("equipment_not_found", "Equipment item was not found.", status_code=404)
    now = datetime.now().astimezone().isoformat()
    conn = db.open_connection(config)
    try:
        conn.execute("BEGIN IMMEDIATE")
        fields = (
            "name",
            "brand",
            "active",
            "retired_at",
            "max_distance_m",
            "max_duration_s",
            "purchased_at",
            "notes",
        )
        values = {field: current[field] for field in fields}
        values.update({field: patch[field] for field in fields if field in patch})
        resulting_default_sports = patch.get("default_sports", current.get("default_sports", []))
        old_default_sports = {str(sport) for sport in current.get("default_sports", [])}
        if values["active"] is False and "default_sports" in patch and resulting_default_sports:
            raise ApiError(
                "inactive_equipment_default",
                "An inactive equipment item cannot be a default for any sport.",
                status_code=400,
            )
        if values["active"] is False and "retired_at" not in patch:
            values["retired_at"] = now
        if values["active"] is True and current["active"] is False and "retired_at" not in patch:
            values["retired_at"] = None
        conn.execute(
            """
            UPDATE equipment_items
            SET name = ?, brand = ?, active = ?, retired_at = ?,
                max_distance_m = ?, max_duration_s = ?, purchased_at = ?,
                notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                values["name"],
                values["brand"],
                values["active"],
                values["retired_at"],
                values["max_distance_m"],
                values["max_duration_s"],
                values["purchased_at"],
                values["notes"],
                now,
                item_id,
            ),
        )
        if "default_sports" in patch or values["active"] is False:
            category_id = int(current["category_id"])
            conn.execute("DELETE FROM equipment_defaults WHERE equipment_id = ?", (item_id,))
            if values["active"] is True and "default_sports" in patch:
                conn.executemany(
                    "INSERT INTO equipment_defaults "
                    "(category_id, sport, equipment_id) VALUES (?, ?, ?)",
                    [(category_id, sport, item_id) for sport in patch["default_sports"]],
                )
        _record_item_event(
            conn,
            item_id,
            event_type=(
                "equipment_item.reactivated"
                if current["active"] is False and values["active"] is True
                else "equipment_item.retired"
                if current["active"] is True and values["active"] is False
                else "equipment_item.updated"
            ),
            now=now,
            details={"changed_fields": sorted(patch)},
        )
        if "default_sports" in patch or values["active"] is False:
            new_default_sports = (
                {str(sport) for sport in resulting_default_sports}
                if values["active"] is True
                else set()
            )
            category_id = int(current["category_id"])
            for sport in sorted(old_default_sports - new_default_sports):
                _record_equipment_relation(
                    conn,
                    aggregate_key=f"equipment_default:{category_id}:{sport}",
                    event_type="equipment_default.removed",
                    table="equipment_defaults",
                    key={"category_id": category_id, "sport": sport},
                    values=None,
                    operation="delete",
                    now=now,
                )
            for sport in sorted(new_default_sports):
                _record_equipment_relation(
                    conn,
                    aggregate_key=f"equipment_default:{category_id}:{sport}",
                    event_type="equipment_default.set",
                    table="equipment_defaults",
                    key={"category_id": category_id, "sport": sport},
                    values={"equipment_id": item_id},
                    operation="upsert",
                    now=now,
                )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise ApiError(
            "equipment_conflict", "Equipment update conflicts with existing data.", status_code=409
        ) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    result = _item_row(config, item_id)
    assert result is not None
    return result
