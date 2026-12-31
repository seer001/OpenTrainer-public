"""Write per-activity R-R series (idempotent replace), mirroring sync/streams.py."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from opentrainer.db.analysis_snapshots import mark_source_data_changed


def write_activity_rr(
    conn: sqlite3.Connection, activity_id: int, rr_ms: Sequence[float]
) -> int:
    """Replace all R-R rows for one activity. Returns #beats written. Caller commits."""
    desired = [(i, float(value)) for i, value in enumerate(rr_ms)]
    current = conn.execute(
        "SELECT seq, rr_ms FROM activity_rr WHERE activity_id = ? ORDER BY seq",
        (activity_id,),
    ).fetchall()
    if [tuple(row) for row in current] == desired:
        return len(desired)
    conn.execute("DELETE FROM activity_rr WHERE activity_id = ?", (activity_id,))
    rows = [(activity_id, seq, value) for seq, value in desired]
    if rows:
        conn.executemany(
            "INSERT INTO activity_rr (activity_id, seq, rr_ms) VALUES (?, ?, ?)", rows
        )
    mark_source_data_changed(conn)
    return len(rows)
