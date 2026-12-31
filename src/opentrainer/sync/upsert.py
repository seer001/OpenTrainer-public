"""UPSERT helper with FIT-vs-API conflict rules.

Conflict resolution:
- New row: insert.
- FIT row: clobbers every non-NULL column it supplies (FIT is authoritative).
- API row: only fills NULLs; never overwrites existing non-null values.

This implements the precedence rule: FIT wins over API for any column that
appears in both. API still fills API-only columns (e.g., training_status fields).
"""

from __future__ import annotations

import sqlite3
from enum import StrEnum
from typing import Any

from opentrainer.db.analysis_snapshots import mark_table_source_data_changed


class Source(StrEnum):
    API = "api"
    FIT = "fit"
    MANUAL = "manual"


def _existing(
    conn: sqlite3.Connection, table: str, where_sql: str, params: tuple
) -> dict | None:
    cur = conn.execute(f"SELECT * FROM {table} WHERE {where_sql}", params)
    cols = [d[0] for d in cur.description]
    row = cur.fetchone()
    if row is None:
        return None
    return dict(zip(cols, row, strict=False))


def _resolve_identity(
    row: dict[str, Any], existing: dict, updates: dict[str, Any]
) -> None:
    """Keep (source, source_activity_id) coherent across writers.

    The two columns describe one provider identity. Letting either move alone
    produces a row that claims to be one provider while holding another's id,
    which is worse than either value on its own.

    Three cases, all decided by who actually holds a provider id:

    * The writer has no id (an activity FIT file, a GPX upload). It matched on
      (start_time, sport) and may still contribute columns, but it must not
      relabel a row that a real provider already identified.
    * The writer has an id and the row has none — a row migrated as 'unknown',
      or a file import a provider later claims. Adopt the pair.
    * Both have ids and they differ. That is a cross-source duplicate, not a
      correction. Keep what is there: a visible duplicate can be resolved by a
      person, a silently rewritten identity cannot.
    """
    incoming_id = row.get("source_activity_id")
    incoming_source = row.get("source")
    existing_id = existing.get("source_activity_id")

    if not incoming_id or not incoming_source:
        updates.pop("source", None)
        updates.pop("source_activity_id", None)
        return
    if existing_id is None:
        updates["source"] = incoming_source
        updates["source_activity_id"] = incoming_id
        return
    if str(existing_id) != str(incoming_id):
        updates.pop("source", None)
        updates.pop("source_activity_id", None)


def upsert_row(
    conn: sqlite3.Connection,
    table: str,
    row: dict[str, Any],
    conflict_keys: list[str],
    source: Source,
    *,
    audit: list[dict] | None = None,
    replace_source: bool = False,
) -> bool:
    """Insert or update `row` in `table`.

    `conflict_keys` identifies the natural key for the row.

    When `replace_source` is true, a source refresh may replace changed
    non-null values. This is used by the API sync for Garmin-owned source
    tables; the default remains the conservative API-only fill behavior.

    When `audit` is provided, any API writes that get dropped because of an
    existing non-null DB value are recorded as entries of the form
    ``{"table": str, "key": {...conflict_keys...}, "dropped": [field, ...]}``.
    Only field names are stored — never values — since values may be large
    (raw_json) or sensitive.
    """
    where_sql = " AND ".join(f"{k}=?" for k in conflict_keys)
    where_params = tuple(row[k] for k in conflict_keys)
    existing = _existing(conn, table, where_sql, where_params)

    if existing is None:
        cols = list(row.keys())
        placeholders = ", ".join("?" * len(cols))
        conn.execute(
            f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})",
            tuple(row[c] for c in cols),
        )
        mark_table_source_data_changed(conn, table)
        return True

    if source is Source.FIT:
        # FIT parsers expose fields that a particular device/file may not carry
        # as None.  Those are "not supplied", not authoritative blank values.
        # In particular, activity FIT files carry no provider id; writing that
        # None used to detach an API-imported activity from its provider identity.
        updates = {
            k: v
            for k, v in row.items()
            if k not in conflict_keys
            and v is not None
            and existing.get(k) != v
        }
    else:  # API: refresh source values unless a FIT row owns the activity.
        fit_protected = (
            replace_source
            and table == "activities"
            and existing.get("fit_file_path") is not None
        )
        if replace_source and not fit_protected:
            updates = {
                k: v
                for k, v in row.items()
                if k not in conflict_keys
                and v is not None
                and existing.get(k) != v
            }
        else:
            updates = {
                k: v
                for k, v in row.items()
                if k not in conflict_keys and v is not None and existing.get(k) is None
            }
        if audit is not None:
            dropped = [
                k
                for k, v in row.items()
                if k not in conflict_keys
                and existing.get(k) is not None
                and existing.get(k) != v
                and (fit_protected or not replace_source)
            ]
            if dropped:
                audit.append({
                    "table": table,
                    "key": {k: row[k] for k in conflict_keys},
                    "dropped": dropped,
                })

    if table == "activities":
        _resolve_identity(row, existing, updates)

    if not updates:
        return False

    set_sql = ", ".join(f"{k}=?" for k in updates)
    conn.execute(
        f"UPDATE {table} SET {set_sql} WHERE {where_sql}",
        tuple(updates.values()) + where_params,
    )
    mark_table_source_data_changed(conn, table)
    return True


def replace_lt_estimate(conn: sqlite3.Connection, row: dict[str, Any]) -> bool:
    """Idempotently write one sport-owned ``lt_estimates`` row.

    Sport is part of the natural key because Garmin can report running and
    cycling thresholds on the same day. ``IS`` makes both nullable key fields
    deterministic; migration 033 adds the matching NULL-safe unique index.
    """
    existing = _existing(
        conn,
        "lt_estimates",
        "date = ? AND method = ? AND sport IS ? AND activity_id IS ?",
        (
            row["date"],
            row["method"],
            row.get("sport"),
            row.get("activity_id"),
        ),
    )
    if existing is None:
        cols = list(row.keys())
        placeholders = ", ".join("?" * len(cols))
        conn.execute(
            f"INSERT INTO lt_estimates ({', '.join(cols)}) VALUES ({placeholders})",
            tuple(row[c] for c in cols),
        )
        mark_table_source_data_changed(conn, "lt_estimates")
        return True

    updates = {
        key: value
        for key, value in row.items()
        if key != "id" and existing.get(key) != value
    }
    if not updates:
        return False
    set_sql = ", ".join(f"{key} = ?" for key in updates)
    conn.execute(
        f"UPDATE lt_estimates SET {set_sql} WHERE id = ?",
        (*updates.values(), existing["id"]),
    )
    mark_table_source_data_changed(conn, "lt_estimates")
    return True
