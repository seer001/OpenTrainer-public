"""Schema tests for equipment tables introduced by migration 013."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from opentrainer.db.migrate import apply_migrations


def _tables(db: Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }


def test_equipment_tables_and_indexes_are_created(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    assert {
        "equipment_categories",
        "equipment_category_sports",
        "equipment_items",
        "equipment_defaults",
        "activity_equipment",
    } <= _tables(db)
    with sqlite3.connect(db) as conn:
        indexes = {
            row[1]
            for row in conn.execute("PRAGMA index_list(activity_equipment)").fetchall()
        }
    assert "idx_activity_equipment_item" in indexes


def test_equipment_category_selection_and_default_replacement(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "INSERT INTO equipment_categories (name, selection_mode, created_at) "
            "VALUES (?, ?, ?)",
            ("Shoes", "single", "2026-07-01T00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO equipment_category_sports (category_id, sport) VALUES (?, ?)",
            (1, "running"),
        )
        conn.executemany(
            "INSERT INTO equipment_items (category_id, name, created_at, updated_at) "
            "VALUES (?, ?, ?, ?)",
            [
                (1, "Daily trainer", "2026-07-01T00:00:00+00:00", "2026-07-01T00:00:00+00:00"),
                (1, "Race shoe", "2026-07-01T00:00:00+00:00", "2026-07-01T00:00:00+00:00"),
            ],
        )
        conn.execute(
            "INSERT INTO equipment_defaults (category_id, sport, equipment_id) VALUES (?, ?, ?)",
            (1, "running", 1),
        )
        conn.execute(
            "INSERT OR REPLACE INTO equipment_defaults "
            "(category_id, sport, equipment_id) VALUES (?, ?, ?)",
            (1, "running", 2),
        )
        assert conn.execute(
            "SELECT equipment_id FROM equipment_defaults "
            "WHERE category_id = 1 AND sport = 'running'"
        ).fetchone() == (2,)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO equipment_categories (name, selection_mode, created_at) "
                "VALUES (?, ?, ?)",
                ("Unsupported", "many", "2026-07-01T00:00:00+00:00"),
            )


def test_retired_equipment_keeps_historical_activity_relation(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) VALUES (?, ?, ?)",
            (1, "2026-07-01T06:00:00+00:00", "running"),
        )
        conn.execute(
            "INSERT INTO equipment_categories (id, name, created_at) VALUES (?, ?, ?)",
            (1, "Shoes", "2026-07-01T00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO equipment_items (id, category_id, name, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (1, 1, "Old shoe", "2026-07-01T00:00:00+00:00", "2026-07-01T00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO activity_equipment (activity_id, equipment_id) VALUES (?, ?)",
            (1, 1),
        )
        conn.execute(
            "UPDATE equipment_items SET active = 0, retired_at = ?, updated_at = ? WHERE id = 1",
            ("2026-07-02", "2026-07-02T00:00:00+00:00"),
        )
        assert conn.execute("SELECT COUNT(*) FROM activity_equipment").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM equipment_items WHERE id = 1")
