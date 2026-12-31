import sqlite3
from pathlib import Path

import pytest

from opentrainer.db.migrate import apply_migrations


def _columns(conn, table):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def test_activity_rr_table_created(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        cols = _columns(conn, "activity_rr")
    assert {"activity_id", "seq", "rr_ms"} <= cols


def test_activity_rr_primary_key_dedupes(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) "
            "VALUES (1, '2026-06-02T00:00:00+00:00', 'running')"
        )
        conn.execute("INSERT INTO activity_rr (activity_id, seq, rr_ms) VALUES (1, 0, 800.0)")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO activity_rr (activity_id, seq, rr_ms) VALUES (1, 0, 810.0)")
