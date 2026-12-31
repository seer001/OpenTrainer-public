import sqlite3
from pathlib import Path

import pytest

from opentrainer.db import migrate
from opentrainer.db.migrate import apply_migrations


def _columns(conn, table):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def test_lt_estimates_table_created(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        cols = _columns(conn, "lt_estimates")
    expected = {
        "id", "date", "activity_id", "method", "sport",
        "lthr_bpm", "lt_speed_mps", "lt_pace_s_per_km", "lt_power_w",
        "hrvt1_bpm", "hrvt1_pace_s_per_km", "hrvt2_bpm", "hrvt2_pace_s_per_km",
        "alpha1_mean", "artifact_pct", "quality", "raw_json",
    }
    assert expected <= cols


def test_lt_estimates_method_check_rejects_unknown(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO lt_estimates (date, method) VALUES ('2026-01-01', 'bogus')"
        )


def test_lt_estimates_identity_includes_sport_and_is_null_safe(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) "
            "VALUES (1, '2026-01-01T00:00:00+00:00', 'running')"
        )
        conn.execute(
            "INSERT INTO lt_estimates (date, method, sport, activity_id) "
            "VALUES ('2026-01-01', 'dfa_a1', 'running', 1)"
        )
        conn.execute(
            "INSERT INTO lt_estimates (date, method, sport, activity_id) "
            "VALUES ('2026-01-01', 'dfa_a1', 'cycling', 1)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO lt_estimates (date, method, sport, activity_id) "
                "VALUES ('2026-01-01', 'dfa_a1', 'running', 1)"
            )

        conn.execute(
            "INSERT INTO lt_estimates (date, method, sport, activity_id) "
            "VALUES ('2026-01-02', 'garmin', 'running', NULL)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO lt_estimates (date, method, sport, activity_id) "
                "VALUES ('2026-01-02', 'garmin', 'running', NULL)"
            )

        conn.execute(
            "INSERT INTO lt_estimates (date, method, sport, activity_id) "
            "VALUES ('2026-01-03', 'garmin', NULL, NULL)"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO lt_estimates (date, method, sport, activity_id) "
                "VALUES ('2026-01-03', 'garmin', NULL, NULL)"
            )


def test_v32_upgrade_preserves_rows_and_adds_sport_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    packaged_dir = migrate.MIGRATIONS_DIR
    through_v32 = tmp_path / "through_v32"
    through_v32.mkdir()
    for version, resource in migrate._list_migrations():
        if version <= 32:
            (through_v32 / resource.name).write_text(
                resource.read_text(encoding="utf-8"),
                encoding="utf-8",
            )

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", through_v32)
    db = tmp_path / "upgrade.db"
    assert apply_migrations(db) == 32
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) "
            "VALUES (1, '2026-01-01T00:00:00+00:00', 'running')"
        )
        conn.execute(
            """
            INSERT INTO lt_estimates (
                id, date, activity_id, method, sport, lthr_bpm,
                lt_speed_mps, lt_power_w, quality, raw_json
            ) VALUES (7, '2026-01-01', 1, 'garmin', NULL, 171, 4.2, 300, 0.9, '{}')
            """
        )
        conn.commit()

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", packaged_dir)
    assert apply_migrations(db) == 33
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT id, date, activity_id, method, sport, lthr_bpm, "
            "lt_speed_mps, lt_power_w, quality, raw_json FROM lt_estimates"
        ).fetchone() == (
            7,
            "2026-01-01",
            1,
            "garmin",
            None,
            171,
            4.2,
            300.0,
            "0.9",
            "{}",
        )
        conn.execute(
            "INSERT INTO lt_estimates (date, activity_id, method, sport) "
            "VALUES ('2026-01-01', 1, 'garmin', 'running')"
        )
        conn.execute(
            "INSERT INTO lt_estimates (date, activity_id, method, sport) "
            "VALUES ('2026-01-01', 1, 'garmin', 'cycling')"
        )
