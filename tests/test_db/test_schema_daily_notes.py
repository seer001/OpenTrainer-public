"""Schema tests for daily subjective notes introduced by migration 013."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from opentrainer.db.migrate import apply_migrations


def test_daily_notes_table_and_score_checks(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO daily_notes "
            "(date, mental_state, fatigue, stress, soreness, note, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("2026-07-01", 4, 2, 3, 1, "Good session", "2026-07-01T20:00:00+00:00"),
        )
        assert conn.execute(
            "SELECT mental_state, fatigue, stress, soreness FROM daily_notes"
        ).fetchone() == (4, 2, 3, 1)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO daily_notes (date, mental_state, updated_at) VALUES (?, ?, ?)",
                ("2026-07-02", 6, "2026-07-02T00:00:00+00:00"),
            )
