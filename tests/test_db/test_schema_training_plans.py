import sqlite3
from pathlib import Path

import pytest

from opentrainer.db.migrate import apply_migrations, required_schema_version


def _tables(db: Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }


def test_planning_tables_created(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    expected = {
        "training_goals", "training_plans", "plan_phases",
        "plan_workouts", "plan_adherence",
    }
    assert expected <= _tables(db)


def test_plan_phase_fk_cascades(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "INSERT INTO training_goals (id, created_at, discipline, event_type, target_date) "
            "VALUES (1, '2026-06-16', 'road_run', '10k', '2026-09-01')"
        )
        conn.execute(
            "INSERT INTO training_plans (id, goal_id, created_at, start_date, race_date) "
            "VALUES (1, 1, '2026-06-16', '2026-06-16', '2026-09-01')"
        )
        conn.execute(
            "INSERT INTO plan_phases (id, plan_id, phase_index, phase_type, start_date, end_date) "
            "VALUES (1, 1, 0, 'base', '2026-06-16', '2026-07-15')"
        )
        conn.execute("DELETE FROM training_plans WHERE id = 1")
        remaining = conn.execute("SELECT COUNT(*) FROM plan_phases").fetchone()[0]
        assert remaining == 0  # ON DELETE CASCADE removed the phase


def test_training_goal_requires_event(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO training_goals (created_at, discipline, target_date) "
            "VALUES ('2026-06-16', 'road_run', '2026-09-01')"  # missing NOT NULL event_type
        )


def test_plan_adherence_has_partial_unique_indexes(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        indexes = {
            row[1]: row[4]
            for row in conn.execute("PRAGMA index_list(plan_adherence)").fetchall()
        }
    assert indexes["uq_plan_adherence_workout_confirmed"] == 1
    assert indexes["uq_plan_adherence_activity_confirmed"] == 1


def test_current_schema_does_not_apply_hidden_repairs(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute("DROP INDEX uq_plan_adherence_workout_confirmed")
        conn.execute("DROP INDEX uq_plan_adherence_activity_confirmed")

    assert apply_migrations(db) == required_schema_version()
    with sqlite3.connect(db) as conn:
        indexes = {
            row[1]: row[4]
            for row in conn.execute("PRAGMA index_list(plan_adherence)").fetchall()
        }
    assert "uq_plan_adherence_workout_confirmed" not in indexes
    assert "uq_plan_adherence_activity_confirmed" not in indexes
