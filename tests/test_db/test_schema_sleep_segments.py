import sqlite3
from pathlib import Path

import pytest

from opentrainer.db.migrate import apply_migrations


def test_sleep_segments_table_created(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        cols = {
            r[1]
            for r in conn.execute("PRAGMA table_info(sleep_segments)").fetchall()
        }
    assert {"start_time", "sleep_level", "label"} <= cols


def test_sleep_segments_pk_is_start_time(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO sleep_segments (start_time, sleep_level, label) "
            "VALUES ('2026-05-01T22:00:00+00:00', 2, 'light')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO sleep_segments (start_time, sleep_level, label) "
                "VALUES ('2026-05-01T22:00:00+00:00', 3, 'deep')"
            )


def test_sleep_segments_label_index_present(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        idx = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
    assert "idx_sleep_segments_label" in idx
