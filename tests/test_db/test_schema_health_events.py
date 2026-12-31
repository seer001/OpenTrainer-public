"""Schema tests for injury/illness context events introduced by migration 013."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from opentrainer.db.migrate import apply_migrations


def test_health_event_checks_and_date_index(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        indexes = {
            row[1]
            for row in conn.execute("PRAGMA index_list(health_events)").fetchall()
        }
        assert "idx_health_events_dates" in indexes
        conn.execute(
            "INSERT INTO health_events "
            "(event_type, start_date, end_date, severity, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "injury",
                "2026-07-01",
                "2026-07-03",
                3,
                "Synthetic soreness",
                "2026-07-01T00:00:00+00:00",
                "2026-07-01T00:00:00+00:00",
            ),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO health_events "
                "(event_type, start_date, severity, title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    "other",
                    "2026-07-04",
                    3,
                    "Invalid type",
                    "2026-07-04T00:00:00+00:00",
                    "2026-07-04T00:00:00+00:00",
                ),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO health_events "
                "(event_type, start_date, end_date, severity, title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "illness",
                    "2026-07-05",
                    "2026-07-04",
                    6,
                    "Invalid range",
                    "2026-07-05T00:00:00+00:00",
                    "2026-07-05T00:00:00+00:00",
                ),
            )
