"""FIT import orchestrator.

For each .fit on the mounted watch:
  Activity:
    1. Capture under the content-addressed archive (dedupe by sha256).
    2. Parse activity → UPSERT activities (FIT wins).
    3. Parse records → non-null FIT values win at each natural key.
    4. Parse laps → preserve source/quality/archive provenance.
  Monitor:
    1. Capture first; keep parse failures as evidence.
    2. Parse `monitoring` HR → INSERT OR REPLACE intraday_hr.
    3. Parse `stress_level` → INSERT OR REPLACE intraday_stress.
  Sleep:
    1. Capture first; keep parse failures as evidence.
    2. Parse `sleep_level` segments → INSERT OR REPLACE sleep_segments.
    3. Aggregate stage durations → UPSERT daily_wellness (FIT wins).
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from opentrainer.archive.repository import ArchiveCapture, ArchiveRepository
from opentrainer.db.analysis_snapshots import mark_source_data_changed
from opentrainer.db.coordination import maintenance_lock
from opentrainer.db.migrate import current_version, required_schema_version
from opentrainer.laps import lap_projection_values
from opentrainer.parsers.activity import (
    parse_fit_activity,
    parse_fit_laps,
    parse_fit_records,
)
from opentrainer.parsers.monitor import (
    parse_monitor_hr,
    parse_monitor_stress,
)
from opentrainer.parsers.sleep import (
    aggregate_sleep_durations,
    parse_sleep_levels,
)
from opentrainer.sources.fit_reader import iter_fit_files
from opentrainer.sources.identity import activity_conflict_keys
from opentrainer.sync.daily import _finish_run, _start_run
from opentrainer.sync.raw_store import register_fit_capture
from opentrainer.sync.upsert import Source, upsert_row

_MAX_FIT_BYTES = 512 * 1024 * 1024


class ImportSchemaMismatch(RuntimeError):
    """Raised when an import is attempted against anything but schema head."""

    def __init__(self, current: int, required: int) -> None:
        self.current_schema_version = current
        self.required_schema_version = required
        direction = "upgrade required" if current < required else "database is newer"
        super().__init__(
            f"FIT import requires schema v{required}; current=v{current} ({direction})"
        )


def require_current_import_schema(db_path: Path) -> int:
    """Require an exact schema match before any import-side filesystem write."""

    current = current_version(db_path)
    required = required_schema_version()
    if current != required:
        raise ImportSchemaMismatch(current, required)
    return current


def validate_fit_content(path: Path) -> None:
    """Fail fast on a malformed/truncated FIT envelope before parser writes."""

    size = path.stat().st_size
    if size < 12:
        raise ValueError("FIT header is truncated")
    if size > _MAX_FIT_BYTES:
        raise ValueError("FIT exceeds the 512 MiB safety limit")
    with path.open("rb") as handle:
        header = handle.read(14)
    header_size = int(header[0])
    if header_size < 12 or header_size > 64 or header_size > size:
        raise ValueError("FIT header size is invalid")
    if header[8:12] != b".FIT":
        raise ValueError("FIT signature is invalid")
    data_size = int.from_bytes(header[4:8], byteorder="little", signed=False)
    expected = header_size + data_size
    # The optional two trailing bytes are the file CRC.
    if size not in {expected, expected + 2}:
        raise ValueError("FIT payload length does not match its header")


def _import_activity(
    conn: sqlite3.Connection,
    dest: Path,
    audit: list[dict] | None = None,
    *,
    source: str = "fit_usb",
    archive_capture_id: int | None = None,
) -> None:
    """Parse a single Activity FIT into activities + records + laps."""
    row = parse_fit_activity(dest)
    conflict_keys = activity_conflict_keys(row)
    upsert_row(conn, "activities", row, conflict_keys, source=Source.FIT, audit=audit)

    if conflict_keys == ["source", "source_activity_id"]:
        activity_id = conn.execute(
            "SELECT id FROM activities WHERE source=? AND source_activity_id=?",
            (row["source"], row["source_activity_id"]),
        ).fetchone()[0]
    else:
        activity_id = conn.execute(
            "SELECT id FROM activities WHERE start_time=? AND sport=?",
            (row["start_time"], row["sport"]),
        ).fetchone()[0]

    records = [
        record for record in parse_fit_records(dest) if record.get("timestamp")
    ]
    for rec in records:
        conn.execute(
            """
            INSERT INTO activity_records (
                activity_id, timestamp, hr, pace_s_per_km, power_w, cadence_spm,
                altitude_m, lat, lon, temperature_c
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(activity_id, timestamp) DO UPDATE SET
                hr = COALESCE(excluded.hr, activity_records.hr),
                pace_s_per_km = COALESCE(
                    excluded.pace_s_per_km, activity_records.pace_s_per_km
                ),
                power_w = COALESCE(excluded.power_w, activity_records.power_w),
                cadence_spm = COALESCE(
                    excluded.cadence_spm, activity_records.cadence_spm
                ),
                altitude_m = COALESCE(
                    excluded.altitude_m, activity_records.altitude_m
                ),
                lat = COALESCE(excluded.lat, activity_records.lat),
                lon = COALESCE(excluded.lon, activity_records.lon),
                temperature_c = COALESCE(
                    excluded.temperature_c, activity_records.temperature_c
                )
            """,
            (
                activity_id,
                rec["timestamp"],
                rec.get("hr"),
                rec.get("pace_s_per_km"),
                rec.get("power_w"),
                rec.get("cadence_spm"),
                rec.get("altitude_m"),
                rec.get("lat"),
                rec.get("lon"),
                rec.get("temperature_c"),
            ),
        )
    laps = parse_fit_laps(dest)
    for lap in laps:
        projected = lap_projection_values(
            {**lap, "archive_capture_id": archive_capture_id},
            default_source=source,
        )
        conn.execute(
            "INSERT OR REPLACE INTO activity_laps "
            "(activity_id, lap_index, duration_s, distance_m, avg_hr, avg_power_w, "
            " source, source_lap_key, archive_capture_id, lap_kind, quality_flag, "
            " is_canonical) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                activity_id,
                projected["lap_index"],
                projected.get("duration_s"),
                projected.get("distance_m"),
                projected.get("avg_hr"),
                projected.get("avg_power_w"),
                projected["source"],
                projected["source_lap_key"],
                projected["archive_capture_id"],
                projected["lap_kind"],
                projected["quality_flag"],
                projected["is_canonical"],
            ),
        )
    now = datetime.now(UTC).isoformat()
    conn.execute(
        """
        INSERT INTO activity_data_coverage (
            activity_id, domain, state, source, parser_version, item_count,
            archive_capture_id, checked_at, last_success_at
        ) VALUES (?, 'records', ?, ?, 'fit_activity:v1', ?, ?, ?, ?)
        ON CONFLICT(activity_id, domain) DO UPDATE SET
            state = excluded.state,
            source = excluded.source,
            parser_version = excluded.parser_version,
            item_count = excluded.item_count,
            archive_capture_id = excluded.archive_capture_id,
            checked_at = excluded.checked_at,
            last_success_at = excluded.last_success_at,
            error_code = NULL,
            error_message = NULL
        """,
        (
            activity_id,
            "complete" if records else "not_provided",
            source,
            len(records),
            archive_capture_id,
            now,
            now,
        ),
    )
    conn.execute(
        """
        INSERT INTO activity_data_coverage (
            activity_id, domain, state, source, parser_version, item_count,
            archive_capture_id, checked_at, last_success_at
        ) VALUES (?, 'laps', ?, ?, 'fit_activity:v1', ?, ?, ?, ?)
        ON CONFLICT(activity_id, domain) DO UPDATE SET
            state = excluded.state,
            source = excluded.source,
            parser_version = excluded.parser_version,
            item_count = excluded.item_count,
            archive_capture_id = excluded.archive_capture_id,
            checked_at = excluded.checked_at,
            last_success_at = excluded.last_success_at,
            error_code = NULL,
            error_message = NULL
        """,
        (
            activity_id,
            "complete" if laps else "not_provided",
            source,
            len(laps),
            archive_capture_id,
            now,
            now,
        ),
    )
    mark_source_data_changed(conn)


def _import_monitor(conn: sqlite3.Connection, dest: Path) -> None:
    """Parse a single Monitor FIT into intraday_hr + intraday_stress."""
    for ts, hr in parse_monitor_hr(dest):
        conn.execute(
            "INSERT OR REPLACE INTO intraday_hr (timestamp, hr) VALUES (?, ?)",
            (ts, hr),
        )
    for ts, v in parse_monitor_stress(dest):
        conn.execute(
            "INSERT OR REPLACE INTO intraday_stress "
            "(timestamp, stress_score) VALUES (?, ?)",
            (ts, v),
        )
    mark_source_data_changed(conn)


def _import_sleep(
    conn: sqlite3.Connection,
    dest: Path,
    audit: list[dict] | None = None,
) -> None:
    """Parse a single Sleep FIT into sleep_segments + daily_wellness rollup."""
    segments = parse_sleep_levels(dest)
    for seg in segments:
        conn.execute(
            "INSERT OR REPLACE INTO sleep_segments "
            "(start_time, sleep_level, label) VALUES (?, ?, ?)",
            (seg["start_time"], seg["sleep_level"], seg["label"]),
        )
    totals = aggregate_sleep_durations(segments)
    if segments and totals:
        date_key = datetime.fromisoformat(segments[0]["start_time"]).date().isoformat()
        upsert_row(
            conn,
            table="daily_wellness",
            row={
                "date": date_key,
                "sleep_deep_s": totals.get("deep") or None,
                "sleep_light_s": totals.get("light") or None,
                "sleep_rem_s": totals.get("rem") or None,
                "sleep_awake_s": totals.get("awake") or None,
                "sleep_duration_s": (
                    sum(totals.get(k, 0) for k in ("deep", "light", "rem"))
                    or None
                ),
            },
            conflict_keys=["date"],
            source=Source.FIT,
            audit=audit,
        )
    if segments:
        mark_source_data_changed(conn)


def _activity_projection_present(conn: sqlite3.Connection, path: Path) -> bool:
    row = parse_fit_activity(path)
    start_time = row.get("start_time")
    sport = row.get("sport")
    if not start_time or not sport:
        return False
    activity = conn.execute(
        "SELECT id FROM activities WHERE start_time = ? AND sport = ?",
        (start_time, sport),
    ).fetchone()
    if activity is None:
        return False
    activity_id = int(activity[0])

    expected_records = {
        str(record["timestamp"])
        for record in parse_fit_records(path)
        if record.get("timestamp")
    }
    if expected_records:
        projected_records = {
            str(result[0])
            for result in conn.execute(
                "SELECT timestamp FROM activity_records WHERE activity_id = ?",
                (activity_id,),
            ).fetchall()
        }
        if not expected_records.issubset(projected_records):
            return False
    records_coverage = conn.execute(
        """
        SELECT state, item_count
        FROM activity_data_coverage
        WHERE activity_id = ? AND domain = 'records'
        """,
        (activity_id,),
    ).fetchone()
    if records_coverage != (
        "complete" if expected_records else "not_provided",
        len(expected_records),
    ):
        return False

    expected_laps = parse_fit_laps(path)
    if expected_laps:
        projected_laps = int(
            conn.execute(
                "SELECT COUNT(*) FROM activity_laps WHERE activity_id = ?",
                (activity_id,),
            ).fetchone()[0]
        )
        if projected_laps < len(expected_laps):
            return False
    laps_coverage = conn.execute(
        """
        SELECT state, item_count
        FROM activity_data_coverage
        WHERE activity_id = ? AND domain = 'laps'
        """,
        (activity_id,),
    ).fetchone()
    return laps_coverage == (
        "complete" if expected_laps else "not_provided",
        len(expected_laps),
    )


def _monitor_projection_present(conn: sqlite3.Connection, path: Path) -> bool:
    heart_rates = list(parse_monitor_hr(path))
    stress = list(parse_monitor_stress(path))
    for timestamp, _value in heart_rates:
        if conn.execute(
            "SELECT 1 FROM intraday_hr WHERE timestamp = ?", (timestamp,)
        ).fetchone() is None:
            return False
    for timestamp, _value in stress:
        if conn.execute(
            "SELECT 1 FROM intraday_stress WHERE timestamp = ?", (timestamp,)
        ).fetchone() is None:
            return False
    return True


def _sleep_projection_present(conn: sqlite3.Connection, path: Path) -> bool:
    for segment in parse_sleep_levels(path):
        if conn.execute(
            "SELECT 1 FROM sleep_segments WHERE start_time = ? AND sleep_level = ?",
            (segment["start_time"], segment["sleep_level"]),
        ).fetchone() is None:
            return False
    return True


def _projection_present(conn: sqlite3.Connection, capture: ArchiveCapture) -> bool:
    validate_fit_content(capture.path)
    if capture.domain == "fit_activity":
        return _activity_projection_present(conn, capture.path)
    if capture.domain == "fit_monitor":
        return _monitor_projection_present(conn, capture.path)
    if capture.domain == "fit_sleep":
        return _sleep_projection_present(conn, capture.path)
    return False


def _project_fit_capture(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
    *,
    audit: list[dict[str, Any]],
) -> None:
    validate_fit_content(capture.path)
    if capture.domain == "fit_activity":
        _import_activity(
            conn,
            capture.path,
            audit=audit,
            source="fit_usb",
            archive_capture_id=capture.id,
        )
    elif capture.domain == "fit_monitor":
        _import_monitor(conn, capture.path)
    elif capture.domain == "fit_sleep":
        _import_sleep(conn, capture.path, audit=audit)
    else:
        raise ValueError(f"unsupported FIT archive domain: {capture.domain}")


def run_fit_import(*, db_path: Path, raw_dir: Path, mount: Path) -> int:
    require_current_import_schema(db_path)
    items = 0
    successes = 0
    audit: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    with maintenance_lock(db_path):
        # Re-check while holding the maintenance lock so a schema cutover
        # cannot race the import after the first read-only guard.
        require_current_import_schema(db_path)
        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.execute("PRAGMA foreign_keys = ON")
            run_id = _start_run(conn, "fit")
            conn.commit()
            repository = ArchiveRepository(conn, raw_dir)
            try:
                for ff in iter_fit_files(mount):
                    if ff.kind not in ("activity", "monitor", "sleep"):
                        continue
                    try:
                        registration = register_fit_capture(
                            conn, raw_dir, ff.path
                        )
                        capture = registration.capture
                        outcome = repository.project_capture(
                            capture,
                            lambda current: _project_fit_capture(
                                conn, current, audit=audit
                            ),
                            projection_present=lambda current: _projection_present(
                                conn, current
                            ),
                        )
                    except Exception as exc:
                        # A capture/storage failure has no trustworthy archive
                        # row to update, but it must not roll back other files.
                        conn.rollback()
                        failures.append(
                            {
                                "kind": ff.kind,
                                "status": "capture_failed",
                                "error_type": type(exc).__name__,
                            }
                        )
                        continue

                    if outcome.succeeded:
                        successes += 1
                        conn.execute(
                            "UPDATE raw_files SET parsed_at=? WHERE path=?",
                            (
                                datetime.now(UTC).isoformat(),
                                str(outcome.capture.path),
                            ),
                        )
                        if outcome.status != "already_projected":
                            items += 1
                    else:
                        failures.append(
                            {
                                "kind": ff.kind,
                                "sha256": outcome.capture.sha256,
                                "status": "parse_failed",
                            }
                        )
                    # Make every capture/result durable independently. A later
                    # bad file therefore cannot erase earlier successful work.
                    conn.commit()

                if failures:
                    status = "partial" if successes else "failure"
                    error = (
                        f"{len(failures)} FIT file(s) failed; "
                        "raw capture evidence was preserved"
                    )
                else:
                    status = "success"
                    error = None
                notes = [*audit, *failures]
                _finish_run(
                    conn,
                    run_id,
                    status,
                    items,
                    error=error,
                    notes=notes or None,
                )
                conn.commit()
                return items
            except Exception as exc:
                conn.rollback()
                _finish_run(
                    conn,
                    run_id,
                    "failure",
                    items,
                    error=f"FIT import aborted: {type(exc).__name__}",
                    notes=[*audit, *failures] or None,
                )
                conn.commit()
                raise
