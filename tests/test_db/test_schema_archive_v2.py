from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

import opentrainer.db.migrate as migrate
from opentrainer.db.migrate import (
    apply_migrations,
    current_version,
    required_schema_version,
)


def _copy_migrations_through(destination: Path, version_limit: int) -> None:
    destination.mkdir()
    for version, resource in migrate._list_migrations():
        if version <= version_limit:
            (destination / resource.name).write_text(
                resource.read_text(encoding="utf-8"), encoding="utf-8"
            )


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _insert_blob(conn: sqlite3.Connection, *, digest: str = "a" * 64) -> None:
    conn.execute(
        "INSERT INTO archive_blobs "
        "(sha256, relative_path, byte_size, stored_at, media_type) "
        "VALUES (?, ?, 2, '2026-07-20T00:00:00+00:00', 'application/json')",
        (digest, f"sha256/{digest[:2]}/{digest}"),
    )


def test_archive_v2_schema_is_introspectable_and_content_addressed(
    tmp_path: Path,
) -> None:
    db = tmp_path / "tracker.db"
    assert apply_migrations(db) == required_schema_version()

    with sqlite3.connect(db) as conn:
        tables = {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {
            "archive_blobs",
            "archive_captures",
            "sync_jobs",
            "sync_job_items",
            "sync_cursors",
            "local_events",
            "export_outbox",
            "activity_data_coverage",
        } <= tables
        assert {
            "sha256",
            "relative_path",
            "byte_size",
            "stored_at",
            "storage_version",
        } <= _columns(conn, "archive_blobs")
        assert {
            "blob_sha256",
            "domain",
            "source",
            "source_key",
            "captured_at",
            "parser_version",
            "parse_status",
            "parse_error",
            "coverage_provenance",
        } <= _columns(conn, "archive_captures")
        capture_fks = {
            (str(row[2]), str(row[3]), str(row[4]))
            for row in conn.execute("PRAGMA foreign_key_list(archive_captures)")
        }
        assert ("archive_blobs", "blob_sha256", "sha256") in capture_fks

        _insert_blob(conn)
        capture_id = conn.execute(
            """
            INSERT INTO archive_captures (
                blob_sha256, domain, source, source_key, captured_at,
                parser_name, parser_version, parse_status,
                coverage_provenance, metadata_json
            ) VALUES (
                ?, 'sleep', 'garmin_api', '2026-07-19',
                '2026-07-20T00:00:00+00:00', 'sleep', '2',
                'parsed', 'original_payload', '{"page": 1}'
            )
            """,
            ("a" * 64,),
        ).lastrowid
        assert capture_id == 1

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO archive_blobs "
                "(sha256, relative_path, byte_size, stored_at) "
                "VALUES (?, 'sha256/invalid', 1, '2026-07-20')",
                ("not-a-sha",),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO archive_blobs "
                "(sha256, relative_path, byte_size, stored_at) "
                "VALUES (?, '/absolute/raw.json', 1, '2026-07-20')",
                ("b" * 64,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO archive_captures (
                    blob_sha256, domain, source, source_key, captured_at,
                    parse_status, coverage_provenance
                ) VALUES (?, 'sleep', 'garmin_api', 'bad', '2026-07-20',
                          'failed', 'original_payload')
                """,
                ("a" * 64,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO archive_captures (
                    blob_sha256, domain, source, source_key, captured_at,
                    parse_status, coverage_provenance, metadata_json
                ) VALUES (?, 'sleep', 'garmin_api', 'bad-json',
                          '2026-07-20', 'stored', 'original_payload', '{')
                """,
                ("a" * 64,),
            )


def test_durable_sync_jobs_keep_domain_items_and_cursors_independent(
    tmp_path: Path,
) -> None:
    db = tmp_path / "tracker.db"
    apply_migrations(db)

    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        job_id = conn.execute(
            """
            INSERT INTO sync_jobs (
                job_key, operation, submitted_by, status, submitted_at,
                requested_from, requested_through, parameters_json,
                total_items, completed_items, failed_items
            ) VALUES (
                'job-1', 'overlap', 'cli', 'partial',
                '2026-07-20T00:00:00+00:00', '2026-07-14', '2026-07-20',
                '{"domains":["records","laps"]}', 2, 1, 1
            )
            """
        ).lastrowid
        assert job_id == 1
        records_item = conn.execute(
            """
            INSERT INTO sync_job_items (
                job_id, ordinal, domain, item_key, status, attempts,
                cursor_before, cursor_after
            ) VALUES (?, 1, 'records', 'activity:42', 'success', 1, '41', '42')
            """,
            (job_id,),
        ).lastrowid
        conn.execute(
            """
            INSERT INTO sync_job_items (
                job_id, ordinal, domain, item_key, status, attempts,
                error_code, error_message
            ) VALUES (?, 2, 'laps', 'activity:42', 'failed', 1,
                      'upstream_timeout', 'retryable')
            """,
            (job_id,),
        )
        conn.execute(
            """
            INSERT INTO sync_cursors (
                domain, cursor_key, cursor_value, coverage_start,
                coverage_through, last_success_at, last_job_item_id, updated_at
            ) VALUES (
                'records', 'activities', '42', '2026-07-14', '2026-07-20',
                '2026-07-20T00:01:00+00:00', ?, '2026-07-20T00:01:00+00:00'
            )
            """,
            (records_item,),
        )
        assert conn.execute(
            "SELECT status, completed_items, failed_items FROM sync_jobs"
        ).fetchone() == ("partial", 1, 1)
        assert conn.execute(
            "SELECT domain, cursor_value FROM sync_cursors"
        ).fetchall() == [("records", "42")]

        # A successful records item never prevents a separate laps item.
        assert conn.execute(
            "SELECT domain, status FROM sync_job_items ORDER BY ordinal"
        ).fetchall() == [("records", "success"), ("laps", "failed")]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO sync_job_items "
                "(job_id, domain, item_key) VALUES (?, 'laps', 'activity:42')",
                (job_id,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO sync_jobs "
                "(job_key, operation, submitted_by, status, submitted_at) "
                "VALUES ('job-bad', 'daily', 'api', 'unknown', '2026-07-20')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO sync_job_items "
                "(job_id, domain, item_key) VALUES (999, 'laps', 'missing')"
            )


def test_local_event_ledger_is_immutable_and_outbox_is_idempotent(
    tmp_path: Path,
) -> None:
    db = tmp_path / "tracker.db"
    apply_migrations(db)

    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        event_id = conn.execute(
            """
            INSERT INTO local_events (
                event_key, aggregate_type, aggregate_key, event_type,
                occurred_at, recorded_at, payload_json
            ) VALUES (
                'event-1', 'annotation', 'activity:42', 'annotation.updated',
                '2026-07-20T01:00:00+00:00',
                '2026-07-20T01:00:01+00:00',
                '{"rpe":7}'
            )
            """
        ).lastrowid
        conn.execute(
            """
            INSERT INTO export_outbox (
                local_event_id, destination, created_at, available_at
            ) VALUES (?, 'archive', '2026-07-20T01:00:01+00:00',
                      '2026-07-20T01:00:01+00:00')
            """,
            (event_id,),
        )

        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute(
                "UPDATE local_events SET payload_json = '{}' WHERE id = ?",
                (event_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute("DELETE FROM local_events WHERE id = ?", (event_id,))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO local_events (
                    event_key, aggregate_type, aggregate_key, event_type,
                    occurred_at, recorded_at, payload_json
                ) VALUES ('event-bad', 'note', 'daily:1', 'note.updated',
                          '2026-07-20', '2026-07-20', '{')
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO export_outbox (
                    local_event_id, destination, created_at, available_at
                ) VALUES (?, 'archive', '2026-07-20', '2026-07-20')
                """,
                (event_id,),
            )


def test_lap_provenance_coverage_and_single_active_plan_constraints(
    tmp_path: Path,
) -> None:
    db = tmp_path / "tracker.db"
    apply_migrations(db)

    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) "
            "VALUES (1, '2026-07-20T00:00:00+00:00', 'running')"
        )
        conn.execute(
            """
            INSERT INTO activity_laps (
                activity_id, lap_index, duration_s, distance_m,
                source, source_lap_key, lap_kind, quality_flag, is_canonical
            ) VALUES (
                1, 1, 30, 0, 'garmin_api', 'lap:1',
                'event', 'zero_distance', 0
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO activity_data_coverage (
                activity_id, domain, state, source, item_count
            ) VALUES (1, ?, ?, 'garmin_api', ?)
            """,
            [
                ("records", "complete", 120),
                ("laps", "partial", 1),
                ("zones", "pending", 0),
            ],
        )
        assert conn.execute(
            "SELECT domain, state FROM activity_data_coverage ORDER BY domain"
        ).fetchall() == [
            ("laps", "partial"),
            ("records", "complete"),
            ("zones", "pending"),
        ]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO activity_laps (
                    activity_id, lap_index, source, lap_kind, quality_flag
                ) VALUES (1, 2, 'garmin_api', 'lap', 'invented')
                """
            )

        conn.execute(
            """
            INSERT INTO training_plans (
                id, created_at, start_date, race_date, status
            ) VALUES (1, '2026-07-01', '2026-07-01', '2026-10-01', 'active')
            """
        )
        conn.execute(
            """
            INSERT INTO training_plans (
                id, created_at, start_date, race_date, status
            ) VALUES (2, '2026-07-02', '2026-07-02', '2026-11-01', 'draft')
            """
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE training_plans SET status = 'active' WHERE id = 2"
            )
        conn.execute(
            "UPDATE training_plans SET status = 'archived' WHERE id = 1"
        )
        conn.execute("UPDATE training_plans SET status = 'active' WHERE id = 2")
        assert conn.execute(
            "SELECT id FROM training_plans WHERE status = 'active'"
        ).fetchall() == [(2,)]


def test_candidate_migration_preserves_v18_source_and_legacy_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    packaged = migrate.MIGRATIONS_DIR
    through_v18 = tmp_path / "migrations-v18"
    _copy_migrations_through(through_v18, 18)
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", through_v18)
    source = tmp_path / "source.db"
    assert apply_migrations(source) == 18
    with sqlite3.connect(source) as conn:
        conn.execute(
            "INSERT INTO raw_files "
            "(path, sha256, source, captured_at, parsed_at) "
            "VALUES ('/legacy/raw/a.fit', ?, 'fit_usb', '2026-07-19', NULL)",
            ("c" * 64,),
        )
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) "
            "VALUES (1, '2026-07-19T00:00:00+00:00', 'running')"
        )
        conn.execute(
            "INSERT INTO activity_records "
            "(activity_id, timestamp, hr) "
            "VALUES (1, '2026-07-19T00:00:01+00:00', 140)"
        )
        conn.execute(
            "INSERT INTO activity_laps "
            "(activity_id, lap_index, duration_s, distance_m) "
            "VALUES (1, 1, 60, 200)"
        )
        conn.execute(
            "INSERT INTO activity_zones "
            "(activity_id, zone_type, zone_index, time_s) "
            "VALUES (1, 'hr', 1, 60)"
        )
        conn.execute(
            """
            INSERT INTO training_plans (
                id, created_at, start_date, race_date, status
            ) VALUES (1, '2026-07-01', '2026-07-01', '2026-10-01', 'active')
            """
        )
    source_hash = _sha256(source)
    candidate = tmp_path / "candidate.db"
    # Mirror the production rehearsal path: SQLite's online backup includes
    # committed WAL frames, whereas copying only the main file can lose them.
    with sqlite3.connect(source) as source_conn, sqlite3.connect(candidate) as target_conn:
        source_conn.backup(target_conn)

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", packaged)
    assert apply_migrations(candidate) == required_schema_version()

    assert current_version(source) == 18
    assert _sha256(source) == source_hash
    with sqlite3.connect(candidate) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute(
            "SELECT path, sha256, source FROM raw_files"
        ).fetchall() == [("/legacy/raw/a.fit", "c" * 64, "fit_usb")]
        assert conn.execute(
            "SELECT source, lap_kind, quality_flag, is_canonical "
            "FROM activity_laps"
        ).fetchall() == [
            ("legacy_db", "unknown", "legacy_unclassified", 1)
        ]
        assert conn.execute(
            "SELECT domain, state, source, item_count "
            "FROM activity_data_coverage ORDER BY domain"
        ).fetchall() == [
            ("laps", "present", "legacy_db_seed", 1),
            ("records", "present", "legacy_db_seed", 1),
            ("zones", "present", "legacy_db_seed", 1),
        ]


def test_multiple_active_plans_fail_before_v22_without_partial_schema(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    packaged = migrate.MIGRATIONS_DIR
    through_v21 = tmp_path / "migrations-v21"
    _copy_migrations_through(through_v21, 21)
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", through_v21)
    db = tmp_path / "duplicate-active.db"
    assert apply_migrations(db) == 21
    with sqlite3.connect(db) as conn:
        conn.executemany(
            """
            INSERT INTO training_plans (
                id, created_at, start_date, race_date, status
            ) VALUES (?, '2026-07-01', '2026-07-01', '2026-10-01', 'active')
            """,
            [(1,), (2,)],
        )

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", packaged)
    with pytest.raises(
        sqlite3.IntegrityError,
        match="multiple active training plans",
    ):
        apply_migrations(db)

    assert current_version(db) == 21
    with sqlite3.connect(db) as conn:
        indexes = {
            str(row[1])
            for row in conn.execute("PRAGMA index_list(training_plans)")
        }
        assert "uq_training_plans_single_active" not in indexes
        assert "source" not in _columns(conn, "activity_laps")
