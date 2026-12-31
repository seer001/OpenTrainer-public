import sqlite3
from pathlib import Path

from opentrainer.db.migrate import apply_migrations


def _cols(conn, table):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def test_migration_005_adds_manual_tables_and_columns(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {"weight_log", "races"} <= tables
        assert {"rpe", "feeling"} <= _cols(conn, "activities")
        assert _cols(conn, "weight_log") >= {"date", "weight_kg", "body_fat_pct", "source"}
        assert _cols(conn, "races") >= {"id", "date", "distance_m", "duration_s", "name"}


def test_migration_005_idempotent(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    apply_migrations(db)  # second run must not error (version already recorded)
    with sqlite3.connect(db) as conn:
        # manual write round-trips through the new tables
        conn.execute(
            "INSERT INTO weight_log (date, weight_kg) VALUES ('2026-06-01', 70.5)"
        )
        conn.execute(
            "INSERT INTO races (date, distance_m, duration_s, name) "
            "VALUES ('2026-05-01', 10000, 2700, 'Test 10k')"
        )
        conn.commit()
        assert conn.execute("SELECT weight_kg FROM weight_log").fetchone()[0] == 70.5
        assert conn.execute("SELECT name FROM races").fetchone()[0] == "Test 10k"
