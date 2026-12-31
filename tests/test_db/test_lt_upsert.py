import sqlite3

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.upsert import replace_lt_estimate


def _row(date, **kw):
    base = {
        "date": date, "activity_id": None, "method": "garmin", "sport": "running",
        "lthr_bpm": None, "lt_speed_mps": None, "lt_pace_s_per_km": None,
        "lt_power_w": None, "quality": "ok", "raw_json": None,
    }
    base.update(kw)
    return base


def test_replace_is_idempotent_for_null_activity_id(tmp_path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        replace_lt_estimate(conn, _row("2026-03-02", lthr_bpm=170))
        replace_lt_estimate(conn, _row("2026-03-02", lthr_bpm=178))  # same key, new value
        conn.commit()
        rows = conn.execute(
            "SELECT lthr_bpm FROM lt_estimates WHERE date='2026-03-02' AND method='garmin'"
        ).fetchall()
    assert rows == [(178,)], "should replace, not duplicate, NULL-activity_id rows"


def test_replace_keeps_distinct_dates(tmp_path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        replace_lt_estimate(conn, _row("2025-03-03", lt_speed_mps=0.34))
        replace_lt_estimate(conn, _row("2026-03-02", lthr_bpm=170))
        conn.commit()
        n = conn.execute("SELECT COUNT(*) FROM lt_estimates").fetchone()[0]
    assert n == 2


def test_replace_keeps_same_day_sports_separate(tmp_path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        replace_lt_estimate(conn, _row("2026-03-02", sport="running", lthr_bpm=170))
        replace_lt_estimate(conn, _row("2026-03-02", sport="cycling", lthr_bpm=160))
        replace_lt_estimate(conn, _row("2026-03-02", sport="running", lthr_bpm=177))
        rows = conn.execute(
            "SELECT sport, lthr_bpm FROM lt_estimates ORDER BY sport"
        ).fetchall()
    assert rows == [("cycling", 160), ("running", 177)]


def test_replace_is_idempotent_for_non_null_activity_id(tmp_path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) "
            "VALUES (42, '2026-03-02T00:00:00+00:00', 'running')"
        )
        replace_lt_estimate(conn, _row("2026-03-02", activity_id=42, method="dfa_a1", lthr_bpm=170))
        replace_lt_estimate(conn, _row("2026-03-02", activity_id=42, method="dfa_a1", lthr_bpm=178))
        conn.commit()
        rows = conn.execute(
            "SELECT lthr_bpm FROM lt_estimates WHERE activity_id=42 AND method='dfa_a1'"
        ).fetchall()
    assert rows == [(178,)], "should replace, not duplicate, non-NULL-activity_id rows"
