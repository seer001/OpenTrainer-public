"""Schema tests for preferences, saved views, and dashboard layout."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from opentrainer.db.migrate import apply_migrations


def test_preference_tables_are_created(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    assert {"app_preferences", "saved_views", "dashboard_layouts"} <= tables


def test_saved_view_name_is_unique_per_type_and_defaults_are_singleton(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO saved_views "
            "(view_type, name, config_json, is_default, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                "activities",
                "Recent runs",
                '{"schema_version":1}',
                1,
                "2026-07-01T00:00:00+00:00",
                "2026-07-01T00:00:00+00:00",
            ),
        )
        conn.execute(
            "INSERT INTO saved_views "
            "(view_type, name, config_json, is_default, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                "report",
                "Recent runs",
                '{"schema_version":1}',
                1,
                "2026-07-01T00:00:00+00:00",
                "2026-07-01T00:00:00+00:00",
            ),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO saved_views "
                "(view_type, name, config_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    "activities",
                    "Recent runs",
                    '{"schema_version":1}',
                    "2026-07-01T00:00:00+00:00",
                    "2026-07-01T00:00:00+00:00",
                ),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO saved_views "
                "(view_type, name, config_json, is_default, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    "activities",
                    "Another default",
                    '{"schema_version":1}',
                    1,
                    "2026-07-01T00:00:00+00:00",
                    "2026-07-01T00:00:00+00:00",
                ),
            )


def test_dashboard_layout_has_single_row_id_one(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO dashboard_layouts (id, layout_json, updated_at) VALUES (?, ?, ?)",
            (1, '{"schema_version":1,"panels":[]}', "2026-07-01T00:00:00+00:00"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO dashboard_layouts (id, layout_json, updated_at) VALUES (?, ?, ?)",
                (2, '{"schema_version":1,"panels":[]}', "2026-07-01T00:00:00+00:00"),
            )
