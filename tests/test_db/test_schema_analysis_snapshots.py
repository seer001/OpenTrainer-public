"""Schema tests for versioned derived-analysis snapshots."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from opentrainer.db.migrate import apply_migrations


def test_analysis_snapshot_tables_and_index_are_created(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        indexes = {
            row[1]
            for row in conn.execute("PRAGMA index_list(activity_analysis)").fetchall()
        }
    assert {"activity_analysis", "daily_analysis", "analysis_invalidations"} <= tables
    assert "idx_activity_analysis_version" in indexes


def test_analysis_snapshots_allow_null_metrics_but_require_provenance(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) VALUES (?, ?, ?)",
            (1, "2026-07-01T06:00:00+00:00", "running"),
        )
        conn.execute(
            "INSERT INTO activity_analysis "
            "(activity_id, algorithm_version, inputs_hash, computed_at) VALUES (?, ?, ?, ?)",
            (1, "daily-bundle:v2", "hash-1", "2026-07-01T12:00:00+00:00"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO activity_analysis "
                "(activity_id, inputs_hash, computed_at) VALUES (?, ?, ?)",
                (1, "hash-2", "2026-07-01T12:00:00+00:00"),
            )
        conn.execute(
            "INSERT INTO daily_analysis (date, algorithm_version, computed_at) VALUES (?, ?, ?)",
            ("2026-07-01", "daily-bundle:v2", "2026-07-01T12:00:00+00:00"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO daily_analysis (date, algorithm_version, computed_at) "
                "VALUES (?, ?, ?)",
                ("2026-07-01", "daily-bundle:v2", "2026-07-01T12:01:00+00:00"),
            )


def test_activity_analysis_cascades_when_source_activity_is_deleted(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) VALUES (?, ?, ?)",
            (1, "2026-07-01T06:00:00+00:00", "running"),
        )
        conn.execute(
            "INSERT INTO activity_analysis "
            "(activity_id, algorithm_version, inputs_hash, computed_at) VALUES (?, ?, ?, ?)",
            (1, "daily-bundle:v2", "hash-1", "2026-07-01T12:00:00+00:00"),
        )
        conn.execute("DELETE FROM activities WHERE id = 1")
        assert conn.execute("SELECT COUNT(*) FROM activity_analysis").fetchone()[0] == 0
