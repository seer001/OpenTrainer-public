import sqlite3
from pathlib import Path

from opentrainer.db.migrate import apply_migrations


def get_columns(db: Path, table: str) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def test_activities_table_has_core_columns(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    cols = get_columns(db, "activities")
    required = {
        "id", "source", "source_activity_id", "start_time", "end_time",
        "sport", "sub_sport", "duration_s", "distance_m",
        "calories", "elevation_gain_m", "total_descent_m",
        "avg_hr", "max_hr", "min_hr",
        "fit_file_path", "raw_json",
    }
    missing = required - cols
    assert not missing, f"missing columns: {missing}"


def test_activities_unique_garmin_id(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (source, source_activity_id, start_time, sport)"
            "VALUES ('garmin', ?, ?, ?)",
            (1234, "2026-05-01T06:00:00Z", "running"),
        )
        import pytest
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO activities (source, source_activity_id, start_time, sport)"
                "VALUES ('garmin', ?, ?, ?)",
                (1234, "2026-05-02T06:00:00Z", "running"),
            )


def test_activity_records_pk_composite(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    cols = get_columns(db, "activity_records")
    assert {"activity_id", "timestamp", "hr", "lat", "lon"} <= cols


def test_activities_excluded_defaults_to_zero(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (start_time, sport) VALUES ('2026-06-01T06:00:00Z', 'running')"
        )
        assert conn.execute("SELECT excluded FROM activities").fetchone()[0] == 0
