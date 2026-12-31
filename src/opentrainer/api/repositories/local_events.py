"""Immutable local event writes shared by projection repositories."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from typing import Any

from opentrainer.api.errors import ensure_json_safe


def record_local_event(
    conn: sqlite3.Connection,
    *,
    aggregate_type: str,
    aggregate_key: str,
    event_type: str,
    projection_table: str,
    projection_key: dict[str, Any],
    projection_values: dict[str, Any] | None = None,
    projection_operation: str = "upsert",
    details: dict[str, Any] | None = None,
    occurred_at: str | None = None,
) -> int:
    """Append one replayable event in the caller's projection transaction."""

    now = occurred_at or datetime.now(UTC).isoformat()
    payload = ensure_json_safe(
        {
            "projection": {
                "table": projection_table,
                "operation": projection_operation,
                "key": projection_key,
                "values": projection_values or {},
            },
            "details": details or {},
        }
    )
    cursor = conn.execute(
        """
        INSERT INTO local_events (
            event_key, aggregate_type, aggregate_key, event_type,
            event_schema_version, occurred_at, recorded_at, origin,
            payload_json
        ) VALUES (?, ?, ?, ?, 1, ?, ?, 'local_api', ?)
        """,
        (
            str(uuid.uuid4()),
            aggregate_type,
            aggregate_key,
            event_type,
            now,
            now,
            json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ),
        ),
    )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)
