import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from opentrainer.db.coordination import CoordinationBusy, maintenance_lock
from opentrainer.db.migrate import apply_migrations, required_schema_version
from opentrainer.sync.fit_import import ImportSchemaMismatch, run_fit_import


def test_run_fit_import_copies_and_parses(tmp_path: Path, synthetic_fit_file: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    mount = tmp_path / "GARMIN"
    (mount / "Activity").mkdir(parents=True)
    dest_in_mount = mount / "Activity" / synthetic_fit_file.name
    dest_in_mount.write_bytes(synthetic_fit_file.read_bytes())

    items = run_fit_import(db_path=db, raw_dir=raw_dir, mount=mount)
    assert items >= 1

    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT COUNT(*) FROM activities").fetchone()
        assert rows[0] >= 1
        raw = conn.execute(
            "SELECT COUNT(*) FROM raw_files WHERE source='fit_usb'"
        ).fetchone()
        assert raw[0] >= 1
        laps = conn.execute(
            """
            SELECT source, lap_kind, quality_flag, is_canonical
            FROM activity_laps
            ORDER BY lap_index
            """
        ).fetchall()
        assert all(source == "fit_usb" for source, *_rest in laps)
        coverage = conn.execute(
            """
            SELECT domain, state, source, item_count
            FROM activity_data_coverage
            WHERE domain IN ('records', 'laps')
            ORDER BY domain
            """
        ).fetchall()
        record_count = conn.execute(
            "SELECT COUNT(*) FROM activity_records"
        ).fetchone()[0]
        assert coverage == [
            (
                "laps",
                "complete" if laps else "not_provided",
                "fit_usb",
                len(laps),
            ),
            ("records", "complete", "fit_usb", record_count),
        ]


def test_run_fit_import_idempotent(tmp_path: Path, synthetic_fit_file: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    mount = tmp_path / "GARMIN"
    (mount / "Activity").mkdir(parents=True)
    (mount / "Activity" / synthetic_fit_file.name).write_bytes(
        synthetic_fit_file.read_bytes()
    )

    run_fit_import(db_path=db, raw_dir=raw_dir, mount=mount)
    run_fit_import(db_path=db, raw_dir=raw_dir, mount=mount)

    with sqlite3.connect(db) as conn:
        n_act = conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0]
        n_raw = conn.execute(
            "SELECT COUNT(*) FROM raw_files WHERE source='fit_usb'"
        ).fetchone()[0]
        assert n_act == 1
        assert n_raw == 1


def test_mixed_fit_batch_commits_good_file_and_preserves_failed_capture(
    tmp_path: Path,
    synthetic_fit_file: Path,
) -> None:
    database = tmp_path / "tracker.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(database)
    mount = tmp_path / "GARMIN"
    activity_dir = mount / "Activity"
    activity_dir.mkdir(parents=True)
    (activity_dir / "a-malformed.fit").write_bytes(
        b"\x0c" + b"\x00" * 7 + b".FIT" + b"truncated"
    )
    (activity_dir / "z-valid.fit").write_bytes(synthetic_fit_file.read_bytes())

    assert run_fit_import(db_path=database, raw_dir=raw_dir, mount=mount) == 1
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone() == (1,)
        assert conn.execute(
            "SELECT parse_status, COUNT(*) FROM archive_captures "
            "WHERE domain = 'fit_activity' GROUP BY parse_status "
            "ORDER BY parse_status"
        ).fetchall() == [("failed", 1), ("parsed", 1)]
        assert conn.execute(
            "SELECT status, items_synced FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone() == ("partial", 1)
        failed_path = conn.execute(
            """
            SELECT b.relative_path
            FROM archive_captures c
            JOIN archive_blobs b ON b.sha256 = c.blob_sha256
            WHERE c.parse_status = 'failed'
            """
        ).fetchone()[0]
    assert (raw_dir / failed_path).is_file()


def test_duplicate_fit_repairs_deleted_projection(
    tmp_path: Path,
    synthetic_fit_file: Path,
) -> None:
    database = tmp_path / "tracker.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(database)
    mount = tmp_path / "GARMIN"
    activity_dir = mount / "Activity"
    activity_dir.mkdir(parents=True)
    (activity_dir / "activity.fit").write_bytes(synthetic_fit_file.read_bytes())

    assert run_fit_import(db_path=database, raw_dir=raw_dir, mount=mount) == 1
    with sqlite3.connect(database) as conn:
        conn.execute("DELETE FROM activities")
    assert run_fit_import(db_path=database, raw_dir=raw_dir, mount=mount) == 1

    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone() == (1,)
        assert conn.execute(
            "SELECT COUNT(*), MIN(parse_status) FROM archive_captures "
            "WHERE domain = 'fit_activity'"
        ).fetchone() == (1, "parsed")


@pytest.mark.parametrize("version_delta", [-1, 1])
def test_fit_import_rejects_non_current_schema(
    tmp_path: Path,
    version_delta: int,
) -> None:
    database = tmp_path / "tracker.db"
    apply_migrations(database)
    head = required_schema_version()
    with sqlite3.connect(database) as conn:
        if version_delta < 0:
            conn.execute("DELETE FROM schema_version WHERE version = ?", (head,))
        else:
            conn.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                (head + 1, "2026-07-25T00:00:00+00:00"),
            )

    with pytest.raises(ImportSchemaMismatch):
        run_fit_import(
            db_path=database,
            raw_dir=tmp_path / "raw",
            mount=tmp_path / "GARMIN",
        )
    assert not (tmp_path / "raw").exists()


def test_fit_import_respects_concurrent_maintenance_lock(
    tmp_path: Path,
) -> None:
    database = tmp_path / "tracker.db"
    apply_migrations(database)

    with maintenance_lock(database), ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            run_fit_import,
            db_path=database,
            raw_dir=tmp_path / "raw",
            mount=tmp_path / "GARMIN",
        )
        with pytest.raises(CoordinationBusy):
            future.result(timeout=5)
    assert not (tmp_path / "raw").exists()
