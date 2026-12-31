"""Write per-activity streams / laps / zones (idempotent replace)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable

from opentrainer.db.analysis_snapshots import mark_source_data_changed
from opentrainer.laps import lap_projection_values

_REC_COLS = (
    "timestamp", "hr", "pace_s_per_km", "power_w", "cadence_spm",
    "altitude_m", "lat", "lon", "temperature_c",
    # Present in every stream payload and discarded until migration 029. A FIT
    # import supplies none of them, so those rows carry NULLs here — which is
    # what "the file did not contain this" should look like.
    "performance_condition", "stamina_available_pct", "stamina_potential_pct",
    "body_battery", "distance_m",
)
_LAP_COLS = (
    "lap_index",
    "duration_s",
    "distance_m",
    "avg_hr",
    "avg_pace_s_per_km",
    "avg_power_w",
    "source",
    "source_lap_key",
    "archive_capture_id",
    "lap_kind",
    "quality_flag",
    "is_canonical",
)
_ZONE_COLS = ("zone_type", "zone_index", "time_s", "low_bound", "high_bound")


class SourceWriteCount(int):
    """Integer-compatible row count carrying whether source rows changed."""

    changed: bool

    def __new__(cls, count: int, *, changed: bool) -> SourceWriteCount:
        result = int.__new__(cls, count)
        result.changed = changed
        return result


def _payload_rows(rows: Iterable[dict] | None, columns: tuple[str, ...]) -> list[tuple]:
    return sorted(
        [tuple(row.get(column) for column in columns) for row in (rows or [])],
        key=lambda row: tuple((value is None, value) for value in row),
    )


def _insert_zones(conn: sqlite3.Connection, activity_id: int, zones: Iterable[dict]) -> int:
    rows = [z for z in (zones or []) if z.get("zone_index") is not None]
    if rows:
        cols = ", ".join(("activity_id", *_ZONE_COLS))
        ph = ", ".join("?" * (len(_ZONE_COLS) + 1))
        conn.executemany(
            f"INSERT INTO activity_zones ({cols}) VALUES ({ph})",
            [(activity_id, *(z.get(c) for c in _ZONE_COLS)) for z in rows],
        )
    return len(rows)


def write_activity_zones(
    conn: sqlite3.Connection,
    activity_id: int,
    zones: Iterable[dict],
    *,
    commit: bool = True,
) -> SourceWriteCount:
    """Replace only the zone rows for one activity (records/laps untouched).

    write_activity_streams with the default replace_zones=True would delete
    activity_records too — never use it for a zones-only update. To write
    streams while keeping zones already stored, pass replace_zones=False.
    """
    zone_payload = [zone for zone in (zones or []) if zone.get("zone_index") is not None]
    desired = _payload_rows(zone_payload, _ZONE_COLS)
    current = conn.execute(
        "SELECT zone_type, zone_index, time_s, low_bound, high_bound "
        "FROM activity_zones WHERE activity_id = ? ORDER BY zone_type, zone_index",
        (activity_id,),
    ).fetchall()
    if [tuple(row) for row in current] == desired:
        return SourceWriteCount(len(desired), changed=False)
    conn.execute("DELETE FROM activity_zones WHERE activity_id = ?", (activity_id,))
    n = _insert_zones(
        conn,
        activity_id,
        [dict(zip(_ZONE_COLS, row, strict=True)) for row in desired],
    )
    mark_source_data_changed(conn)
    if commit:
        conn.commit()
    return SourceWriteCount(n, changed=True)


def write_activity_records(
    conn: sqlite3.Connection,
    activity_id: int,
    records: Iterable[dict],
    *,
    commit: bool = True,
) -> SourceWriteCount:
    """Replace only record rows, preserving independently fetched laps/zones."""

    recs = list(records)
    desired = _payload_rows(recs, _REC_COLS)
    current = conn.execute(
        # The same columns the write uses. Comparing a narrower set would
        # report "unchanged" for a payload whose only new information is in
        # the columns left out, and the new series would never land.
        f"SELECT {', '.join(_REC_COLS)} FROM activity_records WHERE activity_id = ? "
        "ORDER BY timestamp",
        (activity_id,),
    ).fetchall()
    if [tuple(row) for row in current] == desired:
        return SourceWriteCount(len(recs), changed=False)
    conn.execute("DELETE FROM activity_records WHERE activity_id = ?", (activity_id,))
    if recs:
        cols = ", ".join(("activity_id", *_REC_COLS))
        placeholders = ", ".join("?" * (len(_REC_COLS) + 1))
        conn.executemany(
            f"INSERT INTO activity_records ({cols}) VALUES ({placeholders})",
            [(activity_id, *(record.get(column) for column in _REC_COLS)) for record in recs],
    )
    mark_source_data_changed(conn)
    if commit:
        conn.commit()
    return SourceWriteCount(len(recs), changed=True)


def write_activity_laps(
    conn: sqlite3.Connection,
    activity_id: int,
    laps: Iterable[dict],
    *,
    commit: bool = True,
) -> SourceWriteCount:
    """Replace only lap rows, preserving independently fetched records/zones."""

    rows = [
        lap_projection_values(lap, default_source="garmin_api")
        for lap in laps
    ]
    desired = _payload_rows(rows, _LAP_COLS)
    current = conn.execute(
        "SELECT lap_index, duration_s, distance_m, avg_hr, avg_pace_s_per_km, "
        "avg_power_w, source, source_lap_key, archive_capture_id, lap_kind, "
        "quality_flag, is_canonical FROM activity_laps "
        "WHERE activity_id = ? ORDER BY lap_index",
        (activity_id,),
    ).fetchall()
    if [tuple(row) for row in current] == desired:
        return SourceWriteCount(len(rows), changed=False)
    conn.execute("DELETE FROM activity_laps WHERE activity_id = ?", (activity_id,))
    if rows:
        cols = ", ".join(("activity_id", *_LAP_COLS))
        placeholders = ", ".join("?" * (len(_LAP_COLS) + 1))
        conn.executemany(
            f"INSERT INTO activity_laps ({cols}) VALUES ({placeholders})",
            [(activity_id, *(lap.get(column) for column in _LAP_COLS)) for lap in rows],
    )
    mark_source_data_changed(conn)
    if commit:
        conn.commit()
    return SourceWriteCount(len(rows), changed=True)


def write_activity_streams(
    conn: sqlite3.Connection,
    activity_id: int,
    records: Iterable[dict],
    laps: Iterable[dict] | None = None,
    zones: Iterable[dict] | None = None,
    *,
    replace_zones: bool = True,
) -> SourceWriteCount:
    """Replace stream/lap rows for one activity. Returns #records written.

    replace_zones=True (default) also replaces zone rows from `zones`.
    replace_zones=False leaves existing activity_zones untouched — use it when
    zones were already stored separately and `zones` is empty/stale.
    """
    recs = list(records)
    laps = [
        lap_projection_values(lap, default_source="garmin_api")
        for lap in (laps or [])
    ]
    desired_records = _payload_rows(recs, _REC_COLS)
    desired_laps = _payload_rows(laps, _LAP_COLS)
    zone_payload = [zone for zone in (zones or []) if zone.get("zone_index") is not None]
    desired_zones = _payload_rows(zone_payload, _ZONE_COLS) if replace_zones else None
    current_records = conn.execute(
        f"SELECT {', '.join(_REC_COLS)} FROM activity_records WHERE activity_id = ? "
        "ORDER BY timestamp",
        (activity_id,),
    ).fetchall()
    current_laps = conn.execute(
        "SELECT lap_index, duration_s, distance_m, avg_hr, avg_pace_s_per_km, "
        "avg_power_w, source, source_lap_key, archive_capture_id, lap_kind, "
        "quality_flag, is_canonical "
        "FROM activity_laps WHERE activity_id = ? ORDER BY lap_index",
        (activity_id,),
    ).fetchall()
    current_zones = (
        conn.execute(
            "SELECT zone_type, zone_index, time_s, low_bound, high_bound "
            "FROM activity_zones WHERE activity_id = ? ORDER BY zone_type, zone_index",
            (activity_id,),
        ).fetchall()
        if replace_zones
        else []
    )
    if (
        [tuple(row) for row in current_records] == desired_records
        and [tuple(row) for row in current_laps] == desired_laps
        and (not replace_zones or [tuple(row) for row in current_zones] == desired_zones)
    ):
        return SourceWriteCount(len(recs), changed=False)

    conn.execute("DELETE FROM activity_records WHERE activity_id = ?", (activity_id,))
    conn.execute("DELETE FROM activity_laps WHERE activity_id = ?", (activity_id,))
    if replace_zones:
        conn.execute("DELETE FROM activity_zones WHERE activity_id = ?", (activity_id,))

    if recs:
        cols = ", ".join(("activity_id", *_REC_COLS))
        ph = ", ".join("?" * (len(_REC_COLS) + 1))
        conn.executemany(
            f"INSERT INTO activity_records ({cols}) VALUES ({ph})",
            [(activity_id, *(r.get(c) for c in _REC_COLS)) for r in recs],
        )
    if laps:
        cols = ", ".join(("activity_id", *_LAP_COLS))
        ph = ", ".join("?" * (len(_LAP_COLS) + 1))
        conn.executemany(
            f"INSERT INTO activity_laps ({cols}) VALUES ({ph})",
            [(activity_id, *(lap.get(c) for c in _LAP_COLS)) for lap in laps],
        )
    if replace_zones:
        _insert_zones(conn, activity_id, zones or [])
    mark_source_data_changed(conn)
    conn.commit()
    return SourceWriteCount(len(recs), changed=True)
