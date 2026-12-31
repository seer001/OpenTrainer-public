from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from opentrainer.archive.repository import ArchiveRepository
from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.repair_cadence import (
    apply_cadence_repair,
    plan_cadence_repair,
)


def _timestamp(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat()


def _activity(
    conn: sqlite3.Connection,
    *,
    activity_id: int = 1,
    source_activity_id: str = "101",
    sport: str = "running",
    summary_cadence: float = 174,
) -> None:
    conn.execute(
        """
        INSERT INTO activities (
            id, source, source_activity_id, start_time, sport,
            avg_cadence_spm, duration_s
        ) VALUES (?, 'garmin', ?, '2023-11-14T22:13:20+00:00', ?, ?, 2)
        """,
        (activity_id, source_activity_id, sport, summary_cadence),
    )


def _records(conn: sqlite3.Connection, activity_id: int = 1) -> None:
    conn.executemany(
        """
        INSERT INTO activity_records (
            activity_id, timestamp, hr, pace_s_per_km, power_w, cadence_spm,
            lat, lon, performance_condition
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (activity_id, _timestamp(1_700_000_000_000), 150, 300, 250, 87, 25.0, 121.5, -1),
            (activity_id, _timestamp(1_700_000_001_000), 151, 299, 251, 88, 25.1, 121.6, 0),
        ],
    )


def _payload(*, second: bool = True) -> dict[str, object]:
    rows = [{"metrics": [1_700_000_000_000, 87]}]
    if second:
        rows.append({"metrics": [1_700_000_001_000, 88]})
    return {
        "metricDescriptors": [
            {"key": "directTimestamp", "metricsIndex": 0},
            {"key": "directRunCadence", "metricsIndex": 1},
        ],
        "activityDetailMetrics": rows,
    }


def _capture(
    conn: sqlite3.Connection,
    raw_dir: Path,
    *,
    source_activity_id: str = "101",
    payload: dict[str, object] | None = None,
) -> int:
    repository = ArchiveRepository(conn, raw_dir)
    capture = repository.capture_json(
        payload or _payload(),
        domain="activity_streams",
        source="garmin_api",
        source_key=f"activity:{source_activity_id}",
        captured_at="2023-11-14T23:00:00+00:00",
        parser_name="activity_streams",
        parser_version="1",
    )
    repository.mark_parsed(capture.id)
    return capture.id


def _database(tmp_path: Path, *, with_capture: bool = True) -> tuple[Path, Path, int | None]:
    db = tmp_path / "tracker.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _activity(conn)
        _records(conn)
        conn.execute(
            "INSERT INTO activity_laps (activity_id, lap_index, duration_s) VALUES (1, 0, 2)"
        )
        conn.execute(
            "INSERT INTO activity_zones "
            "(activity_id, zone_type, zone_index, time_s) VALUES (1, 'hr', 1, 2)"
        )
        capture_id = _capture(conn, raw_dir) if with_capture else None
        conn.commit()
    return db, raw_dir, capture_id


def _dump(db: Path) -> str:
    with sqlite3.connect(db) as conn:
        return "\n".join(conn.iterdump())


def test_dry_run_reports_raw_update_without_mutating_database(tmp_path: Path) -> None:
    db, raw_dir, capture_id = _database(tmp_path)
    before = _dump(db)

    report = plan_cadence_repair(db_path=db, raw_dir=raw_dir)

    assert report.dry_run is True
    assert report.changed_activities == 0
    assert report.changed_records == 0
    assert report.action_counts == {"raw_update": 1}
    item = report.items[0]
    assert item.archive_capture_id == capture_id
    assert item.changed_record_count == 2
    assert item.current_median_spm == 87.5
    assert item.proposed_median_spm == 175.0
    assert _dump(db) == before


def test_apply_changes_only_cadence_and_is_idempotent(tmp_path: Path) -> None:
    db, raw_dir, capture_id = _database(tmp_path)
    with sqlite3.connect(db) as conn:
        before_non_cadence = conn.execute(
            "SELECT timestamp, hr, pace_s_per_km, power_w, lat, lon, "
            "performance_condition FROM activity_records ORDER BY timestamp"
        ).fetchall()

    first = apply_cadence_repair(db_path=db, raw_dir=raw_dir)
    second = apply_cadence_repair(db_path=db, raw_dir=raw_dir)

    assert first.action_counts == {"applied": 1}
    assert first.changed_activities == 1
    assert first.changed_records == 2
    assert second.action_counts == {"unchanged": 1}
    assert second.changed_activities == 0
    assert second.changed_records == 0
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT cadence_spm FROM activity_records ORDER BY timestamp"
        ).fetchall() == [(174.0,), (176.0,)]
        assert conn.execute(
            "SELECT timestamp, hr, pace_s_per_km, power_w, lat, lon, "
            "performance_condition FROM activity_records ORDER BY timestamp"
        ).fetchall() == before_non_cadence
        assert conn.execute("SELECT COUNT(*) FROM activity_laps").fetchone() == (1,)
        assert conn.execute("SELECT COUNT(*) FROM activity_zones").fetchone() == (1,)
        assert conn.execute(
            "SELECT state, source, item_count, archive_capture_id, parser_version "
            "FROM activity_data_coverage WHERE activity_id = 1 AND domain = 'records'"
        ).fetchone() == ("complete", "garmin_api", 2, capture_id, "2")


def test_timestamp_mismatch_blocks_raw_repair(tmp_path: Path) -> None:
    db = tmp_path / "tracker.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _activity(conn)
        _records(conn)
        _capture(conn, raw_dir, payload=_payload(second=False))
        conn.commit()

    report = apply_cadence_repair(db_path=db, raw_dir=raw_dir)

    assert report.action_counts == {"timestamp_mismatch": 1}
    assert report.changed_records == 0
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT cadence_spm FROM activity_records ORDER BY timestamp"
        ).fetchall() == [(87.0,), (88.0,)]


def test_no_raw_capture_is_report_only_even_when_ratio_supports_double(
    tmp_path: Path,
) -> None:
    db, raw_dir, _capture_id = _database(tmp_path, with_capture=False)

    planned = plan_cadence_repair(db_path=db, raw_dir=raw_dir)
    applied = apply_cadence_repair(db_path=db, raw_dir=raw_dir)

    assert planned.action_counts == {"inferred_candidate": 1}
    assert planned.items[0].summary_stream_ratio == 174 / 87.5
    assert applied.action_counts == {"inferred_candidate": 1}
    assert applied.changed_records == 0
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT cadence_spm FROM activity_records ORDER BY timestamp"
        ).fetchall() == [(87.0,), (88.0,)]


def test_tampered_raw_capture_is_never_used_as_repair_evidence(tmp_path: Path) -> None:
    db, raw_dir, _capture_id = _database(tmp_path)
    with sqlite3.connect(db) as conn:
        relative_path = conn.execute(
            "SELECT b.relative_path FROM archive_captures c "
            "JOIN archive_blobs b ON b.sha256 = c.blob_sha256 "
            "WHERE c.domain = 'activity_streams'"
        ).fetchone()[0]
    (raw_dir / relative_path).write_text("{}", encoding="utf-8")

    report = apply_cadence_repair(db_path=db, raw_dir=raw_dir)

    assert report.action_counts == {"invalid_capture": 1}
    assert "checksum" in report.items[0].reason
    assert report.changed_records == 0
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT cadence_spm FROM activity_records ORDER BY timestamp"
        ).fetchall() == [(87.0,), (88.0,)]


def test_raw_gaps_never_erase_fit_owned_cadence(tmp_path: Path) -> None:
    db = tmp_path / "tracker.db"
    raw_dir = tmp_path / "raw"
    payload = {
        "metricDescriptors": [
            {"key": "directTimestamp", "metricsIndex": 0},
        ],
        "activityDetailMetrics": [
            {"metrics": [1_700_000_000_000]},
            {"metrics": [1_700_000_001_000]},
        ],
    }
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _activity(conn)
        _records(conn)
        _capture(conn, raw_dir, payload=payload)
        conn.commit()

    report = apply_cadence_repair(db_path=db, raw_dir=raw_dir)

    assert report.action_counts == {"unchanged": 1}
    assert report.changed_records == 0
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT cadence_spm FROM activity_records ORDER BY timestamp"
        ).fetchall() == [(87.0,), (88.0,)]


def test_walking_is_never_a_multiplier_candidate(tmp_path: Path) -> None:
    db = tmp_path / "tracker.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _activity(conn, sport="walking", summary_cadence=109)
        _records(conn)
        _capture(conn, raw_dir)
        conn.commit()

    report = apply_cadence_repair(db_path=db, raw_dir=raw_dir)

    assert report.action_counts == {"unsupported_sport": 1}
    assert report.changed_records == 0


def test_one_activity_failure_rolls_back_without_corrupting_peers(tmp_path: Path) -> None:
    db = tmp_path / "tracker.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _activity(conn)
        _records(conn)
        _capture(conn, raw_dir)
        _activity(conn, activity_id=2, source_activity_id="202")
        _records(conn, activity_id=2)
        _capture(conn, raw_dir, source_activity_id="202")
        conn.execute(
            """
            CREATE TRIGGER block_first_cadence
            BEFORE UPDATE OF cadence_spm ON activity_records
            WHEN OLD.activity_id = 1
            BEGIN
                SELECT RAISE(ABORT, 'synthetic blocked update');
            END
            """
        )
        conn.commit()

    report = apply_cadence_repair(db_path=db, raw_dir=raw_dir)

    assert report.action_counts == {"applied": 1, "failed": 1}
    assert report.changed_activities == 1
    assert report.changed_records == 2
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT activity_id, cadence_spm FROM activity_records "
            "ORDER BY activity_id, timestamp"
        ).fetchall() == [
            (1, 87.0),
            (1, 88.0),
            (2, 174.0),
            (2, 176.0),
        ]
