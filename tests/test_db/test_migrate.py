import sqlite3
from datetime import UTC, datetime
from os import stat_result
from pathlib import Path

import pytest

import opentrainer.db.migrate as migrate
from opentrainer.db.migrate import (
    apply_migrations,
    current_version,
    required_schema_version,
)


def _stable_file_state(path: Path) -> tuple[int, int, int]:
    state: stat_result = path.stat()
    return state.st_size, state.st_mtime_ns, state.st_ctime_ns


def test_current_version_missing_database_is_pure_read(tmp_path: Path):
    db = tmp_path / "missing" / "tracker.db"

    assert current_version(db) == 0
    assert not db.exists()
    assert not db.parent.exists()


def test_current_version_missing_table_is_pure_read(tmp_path: Path):
    db = tmp_path / "tracker.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE source_row (id INTEGER PRIMARY KEY)")
    before = _stable_file_state(db)

    assert current_version(db) == 0

    assert _stable_file_state(db) == before
    assert not Path(f"{db}-wal").exists()
    assert not Path(f"{db}-shm").exists()
    with sqlite3.connect(db) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    assert tables == {"source_row"}


def test_apply_migrations_creates_schema_version_table(tmp_path: Path):
    db = tmp_path / "test.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_version'"
        ).fetchall()
        assert rows == [("schema_version",)]


def test_apply_migrations_records_version(tmp_path: Path):
    db = tmp_path / "test.db"
    reported = apply_migrations(db)
    packaged_versions = [version for version, _ in migrate._list_migrations()]
    assert reported == max(packaged_versions)
    assert current_version(db) == reported


def test_current_version_sees_wal_committed_rows(tmp_path: Path):
    """A reader must see versions committed while another connection holds the WAL open."""
    db = tmp_path / "t.db"
    apply_migrations(db)
    holder = sqlite3.connect(db)
    holder.execute("SELECT COUNT(*) FROM schema_version").fetchone()
    writer = sqlite3.connect(db)
    writer.execute(
        "INSERT INTO schema_version (version, applied_at) "
        "VALUES (999, '2026-01-01T00:00:00Z')"
    )
    writer.commit()
    try:
        assert current_version(db) == 999
    finally:
        writer.close()
        holder.close()


def test_packaged_migration_resources_are_available():
    migrations = migrate._list_migrations()
    assert [version for version, _ in migrations] == list(
        range(1, required_schema_version() + 1)
    )
    # Derived, not a literal: a version literal here goes stale every release
    # and the failure looks like a migration bug rather than a stale test.
    head = required_schema_version()
    assert migrations[-1][1].name.startswith(f"{head:03d}_")
    assert head == len(migrations)


def test_migration_018_creates_singleton_analysis_revision_state(tmp_path: Path):
    db = tmp_path / "tracker.db"

    assert apply_migrations(db) == required_schema_version()

    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT id, source_revision, built_revision, last_built_as_of "
            "FROM analysis_state"
        ).fetchall()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO analysis_state "
                "(id, source_revision, built_revision) VALUES (2, 0, 0)"
            )
    assert rows == [(1, 0, 0, None)]


def test_migration_023_normalizes_epoch_ms_pr_time_and_preserves_iso(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    packaged_dir = migrate.MIGRATIONS_DIR
    through_v22 = tmp_path / "through-v22"
    _copy_migrations_through(through_v22, 22)
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", through_v22)
    db = tmp_path / "pr-time.db"
    assert apply_migrations(db) == 22

    epoch_ms = 1_717_245_296_123
    iso_value = "2026-06-01T07:08:09+00:00"
    with sqlite3.connect(db) as conn:
        conn.executemany(
            """
            INSERT INTO personal_records (
                garmin_pr_id, type, value, achieved_at
            ) VALUES (?, 'fastest_5k', 1200, ?)
            """,
            [(1, str(epoch_ms)), (2, iso_value)],
        )

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", packaged_dir)
    assert apply_migrations(db) == required_schema_version()
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT garmin_pr_id, achieved_at FROM personal_records ORDER BY garmin_pr_id"
        ).fetchall()

    expected = datetime.fromtimestamp(epoch_ms / 1000, UTC).isoformat(
        timespec="milliseconds"
    )
    assert rows == [(1, expected), (2, iso_value)]


def test_apply_migrations_creates_metadata_tables(tmp_path: Path):
    db = tmp_path / "test.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        names = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    assert {"schema_version", "sync_runs", "raw_files"} <= names


def test_apply_migrations_idempotent(tmp_path: Path):
    db = tmp_path / "test.db"
    apply_migrations(db)
    v1 = current_version(db)
    apply_migrations(db)
    v2 = current_version(db)
    assert v1 == v2


def test_migration_body_and_version_record_roll_back_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    (migrations_dir / "001_ok.sql").write_text(
        "CREATE TABLE stable (id INTEGER PRIMARY KEY);", encoding="utf-8"
    )
    (migrations_dir / "002_version_failure.sql").write_text(
        """
        CREATE TABLE must_rollback (id INTEGER PRIMARY KEY);
        CREATE TRIGGER reject_version_two
        BEFORE INSERT ON schema_version
        WHEN NEW.version = 2
        BEGIN
            SELECT RAISE(ABORT, 'reject version 2');
        END;
        """,
        encoding="utf-8",
    )
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", migrations_dir)

    db = tmp_path / "atomic.db"
    with pytest.raises(sqlite3.IntegrityError, match="reject version 2"):
        apply_migrations(db)

    with sqlite3.connect(db) as conn:
        versions = conn.execute("SELECT version FROM schema_version ORDER BY version").fetchall()
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    assert versions == [(1,)]
    assert "stable" in tables
    assert "must_rollback" not in tables


def test_migration_011_preserves_rows_and_accepts_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    packaged_dir = migrate.MIGRATIONS_DIR
    through_v10 = tmp_path / "through_v10"
    through_v10.mkdir()
    for version, resource in migrate._list_migrations():
        if version <= 10:
            (through_v10 / resource.name).write_text(
                resource.read_text(encoding="utf-8"), encoding="utf-8"
            )

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", through_v10)
    db = tmp_path / "upgrade.db"
    assert apply_migrations(db) == 10
    original = (
        42,
        "2026-07-01T01:02:03+00:00",
        "2026-07-01T01:03:04+00:00",
        "api",
        "success",
        7,
        None,
        "preserve me",
    )
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO sync_runs "
            "(id, started_at, ended_at, mode, status, items_synced, error, notes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            original,
        )

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", packaged_dir)
    assert apply_migrations(db) == required_schema_version()
    with sqlite3.connect(db) as conn:
        preserved = conn.execute(
            "SELECT id, started_at, ended_at, mode, status, items_synced, error, notes "
            "FROM sync_runs WHERE id = 42"
        ).fetchone()
        partial = conn.execute(
            "INSERT INTO sync_runs (started_at, mode, status) VALUES (?, ?, ?)",
            ("2026-07-02T00:00:00+00:00", "api", "partial"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO sync_runs (started_at, mode, status) VALUES (?, ?, ?)",
                ("2026-07-03T00:00:00+00:00", "api", "unknown"),
            )
    assert preserved == original
    assert partial.lastrowid == 43


def _copy_migrations_through(destination: Path, version_limit: int) -> None:
    destination.mkdir()
    for version, resource in migrate._list_migrations():
        if version <= version_limit:
            (destination / resource.name).write_text(
                resource.read_text(encoding="utf-8"), encoding="utf-8"
            )


@pytest.mark.parametrize("duplicate_kind", ["workout", "activity"])
def test_v16_duplicate_plan_adherence_fails_atomically(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    duplicate_kind: str,
) -> None:
    packaged_dir = migrate.MIGRATIONS_DIR
    through_v16 = tmp_path / "migrations-v16"
    _copy_migrations_through(through_v16, 16)
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", through_v16)
    db = tmp_path / f"duplicate-{duplicate_kind}.db"
    assert apply_migrations(db) == 16

    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO training_plans (id, created_at, start_date, race_date) "
            "VALUES (1, '2026-06-01', '2026-06-01', '2026-07-01')"
        )
        conn.execute(
            "INSERT INTO plan_workouts (id, plan_id, date, sport, workout_type) "
            "VALUES (1, 1, '2026-06-02', 'running', 'easy')"
        )
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) "
            "VALUES (1, '2026-06-02T06:00:00+00:00', 'running')"
        )
        if duplicate_kind == "workout":
            conn.executemany(
                "INSERT INTO plan_adherence (plan_workout_id, date) VALUES (1, ?)",
                [("2026-06-02",), ("2026-06-03",)],
            )
        else:
            conn.executemany(
                "INSERT INTO plan_adherence (activity_id, date) VALUES (1, ?)",
                [("2026-06-02",), ("2026-06-03",)],
            )

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", packaged_dir)
    with pytest.raises(sqlite3.IntegrityError, match="duplicate plan adherence"):
        apply_migrations(db)

    assert current_version(db) == 16
    with sqlite3.connect(db) as conn:
        indexes = {
            row[1]
            for row in conn.execute("PRAGMA index_list(plan_adherence)").fetchall()
        }
    assert "uq_plan_adherence_workout_confirmed" not in indexes
    assert "uq_plan_adherence_activity_confirmed" not in indexes


def test_migration_009_backfills_zero_duration_from_raw_json(tmp_path: Path):
    db = tmp_path / "test.db"
    apply_migrations(db)
    raw = (
        '{"summaryDTO": {"movingDuration": 0.0, "duration": 2700.125,'
        ' "elapsedDuration": 2701.5}}'
    )
    with sqlite3.connect(db) as conn:
        # Re-arm 009 so it runs over pre-seeded rows.
        conn.execute("DELETE FROM schema_version WHERE version = 9")
        rows = [
            # API row written before the parser fix: gets backfilled.
            ("2026-01-01T00:00:00+00:00", "indoor_cycling", 0.0, raw, None),
            # FIT-sourced row: authoritative, untouched.
            ("2026-01-02T00:00:00+00:00", "indoor_cycling", 0.0, raw, "x.fit"),
            # Healthy row: untouched.
            ("2026-01-03T00:00:00+00:00", "indoor_cycling", 1800.0, raw, None),
        ]
        conn.executemany(
            "INSERT INTO activities (start_time, sport, duration_s, raw_json,"
            " fit_file_path) VALUES (?, ?, ?, ?, ?)",
            rows,
        )
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        got = conn.execute(
            "SELECT start_time, duration_s FROM activities ORDER BY start_time"
        ).fetchall()
    assert got == [
        ("2026-01-01T00:00:00+00:00", 2700.125),
        ("2026-01-02T00:00:00+00:00", 0.0),
        ("2026-01-03T00:00:00+00:00", 1800.0),
    ]
