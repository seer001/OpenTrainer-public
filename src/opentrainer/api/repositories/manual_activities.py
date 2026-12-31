"""Creating an activity by hand.

This is the path for someone with no watch at all, and for the sessions a watch
never sees — a pool swim on a borrowed lane, a gym session, a run recorded on a
treadmill's own console.

A hand-entered activity is a first-class row: it carries a provider identity
(`manual` plus a locally-issued UUID), it appends a replayable event like every
other local write, and it invalidates the derived analysis so load and fitness
account for it. What it does not do is pretend to be a measurement — the source
says `manual`, and per-second streams simply do not exist.
"""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime
from typing import Any

from opentrainer.api.errors import ApiError
from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.config import Config
from opentrainer.db.analysis_snapshots import mark_source_data_changed
from opentrainer.sources.identity import is_same_workout

# Columns a person can reasonably state. Everything else on `activities` is a
# derived or device-reported field and stays NULL rather than being invented.
_ENTERABLE = (
    "start_time",
    "end_time",
    "sport",
    "sub_sport",
    "duration_s",
    "distance_m",
    "calories",
    "elevation_gain_m",
    "avg_hr",
    "max_hr",
    "rpe",
    "feeling",
)


def _possible_duplicate(
    conn: sqlite3.Connection, row: dict[str, Any]
) -> int | None:
    """The id of an existing activity that looks like the same session.

    Reported, never acted on. Someone entering a session by hand may be
    recording something their watch also captured, and the honest response is
    to say so rather than to refuse the entry or silently merge it.
    """
    candidates = conn.execute(
        "SELECT id, start_time, duration_s, sport FROM activities "
        "WHERE sport = ? AND date(start_time) "
        "BETWEEN date(?, '-1 day') AND date(?, '+1 day')",
        (row["sport"], row["start_time"], row["start_time"]),
    ).fetchall()
    for activity_id, start_time, duration_s, sport in candidates:
        if is_same_workout(
            row["start_time"], row.get("duration_s"), row["sport"],
            start_time, duration_s, sport,
        ):
            return int(activity_id)
    return None


def create_manual_activity(config: Config, payload: dict[str, Any]) -> dict[str, Any]:
    """Insert one hand-entered activity and return its id and duplicate check."""
    row = {key: payload.get(key) for key in _ENTERABLE if payload.get(key) is not None}
    if not row.get("start_time") or not row.get("sport"):
        raise ApiError(
            "invalid_activity",
            "A manual activity needs at least a start time and a sport.",
            status_code=400,
        )
    start_time = _iso(row["start_time"])
    row["start_time"] = start_time
    end_time = _iso(row["end_time"]) if row.get("end_time") else None
    if end_time is not None:
        row["end_time"] = end_time
        if end_time < start_time:
            raise ApiError(
                "invalid_activity",
                "The end time precedes the start time.",
                status_code=400,
            )
        if row.get("duration_s") is None:
            row["duration_s"] = (
                datetime.fromisoformat(end_time) - datetime.fromisoformat(start_time)
            ).total_seconds()
    avg_hr, max_hr = row.get("avg_hr"), row.get("max_hr")
    if avg_hr is not None and max_hr is not None and int(avg_hr) > int(max_hr):
        raise ApiError(
            "invalid_activity",
            "Average heart rate exceeds maximum heart rate.",
            status_code=400,
        )

    row["source"] = "manual"
    row["source_activity_id"] = str(uuid.uuid4())
    row["excluded"] = 0

    with closing(sqlite3.connect(config.db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        duplicate_of = _possible_duplicate(conn, row)
        columns = tuple(row)
        cursor = conn.execute(
            f"INSERT INTO activities ({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)})",
            tuple(row[column] for column in columns),
        )
        activity_id = int(cursor.lastrowid or 0)
        record_local_event(
            conn,
            aggregate_type="activity",
            aggregate_key=f"activity:manual:{row['source_activity_id']}",
            event_type="activity.entered",
            projection_table="activities",
            projection_key={
                "source": "manual",
                "source_activity_id": row["source_activity_id"],
            },
            projection_values={
                key: value for key, value in row.items()
                if key not in {"source", "source_activity_id"}
            },
            details={"source": "local_api"},
        )
        # A new session changes load, fitness and readiness; leave the rebuild
        # itself as a visible operator action rather than hiding it in a POST.
        mark_source_data_changed(conn)
        conn.commit()

    return {"activity_id": activity_id, "possible_duplicate_of": duplicate_of}


def _iso(value: Any) -> str:
    """Normalise to UTC, the storage convention for every activity timestamp.

    The list and calendar queries compare `start_time` as a string against a
    UTC boundary, so a row stored with a local offset sorts by its wall clock
    rather than its instant and silently drops out of date ranges.
    """
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat()
