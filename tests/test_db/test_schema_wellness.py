import sqlite3
from pathlib import Path

from opentrainer.db.migrate import apply_migrations


def tables(db: Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }


def test_all_remaining_tables_created(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    expected = {
        "strength_sets", "swim_lengths", "training_status_daily",
        "daily_wellness", "hrv_nightly",
        "intraday_hr", "intraday_stress", "intraday_spo2",
        "personal_records", "badges",
    }
    assert expected <= tables(db)


def test_daily_wellness_date_is_pk(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO daily_wellness (date) VALUES ('2026-05-01')")
        import pytest
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO daily_wellness (date) VALUES ('2026-05-01')")
