"""Schema and preservation tests for migration 012."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import opentrainer.db.migrate as migrate
from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.upsert import Source, upsert_row


def _tables(db: Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }


def _insert_activity(conn: sqlite3.Connection, activity_id: int = 1) -> None:
    conn.execute(
        "INSERT INTO activities (id, source, source_activity_id, start_time, sport)"
        "VALUES (?, 'garmin', ?, ?, ?)",
        (activity_id, 10_000 + activity_id, "2026-07-01T06:00:00+00:00", "running"),
    )


def test_activity_annotation_tables_and_index_are_created(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)

    assert {
        "activity_types",
        "activity_annotations",
        "tags",
        "activity_tags",
    } <= _tables(db)
    with sqlite3.connect(db) as conn:
        indexes = {row[1] for row in conn.execute("PRAGMA index_list(activity_tags)")}
        tag_columns = {
            str(row[1]): (str(row[2]), int(row[3]), str(row[4]))
            for row in conn.execute("PRAGMA table_info(tags)")
        }
        tag_indexes = {row[1] for row in conn.execute("PRAGMA index_list(tags)")}
    assert "idx_activity_tags_tag" in indexes
    assert tag_columns["active"] == ("INTEGER", 1, "1")
    assert "idx_tags_active_name" in tag_indexes


def test_annotation_and_tag_foreign_keys_cascade_with_activity(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        _insert_activity(conn)
        conn.execute(
            "INSERT INTO activity_types (name, sport, created_at) VALUES (?, ?, ?)",
            ("Quality", "running", "2026-07-01T00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO activity_annotations "
            "(activity_id, title, activity_type_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (1, "Synthetic interval", 1, "2026-07-01T00:00:00+00:00", "2026-07-01T00:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO tags (name, created_at) VALUES (?, ?)",
            ("Tempo", "2026-07-01T00:00:00+00:00"),
        )
        conn.execute("INSERT INTO activity_tags (activity_id, tag_id) VALUES (?, ?)", (1, 1))
        conn.execute("DELETE FROM activities WHERE id = 1")

        assert conn.execute("SELECT COUNT(*) FROM activity_annotations").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM activity_tags").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM activity_types").fetchone()[0] == 1


def test_annotation_constraints_and_case_insensitive_names(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        _insert_activity(conn)
        conn.execute(
            "INSERT INTO tags (name, created_at) VALUES (?, ?)",
            ("Easy", "2026-07-01T00:00:00+00:00"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO tags (name, created_at) VALUES (?, ?)",
                ("easy", "2026-07-01T00:00:01+00:00"),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE tags SET active = 2 WHERE name = 'Easy'")

        conn.execute(
            "INSERT INTO activity_annotations "
            "(activity_id, created_at, updated_at) VALUES (?, ?, ?)",
            (1, "2026-07-01T00:00:00+00:00", "2026-07-01T00:00:00+00:00"),
        )
        row = conn.execute(
            "SELECT include_in_vo2max, version FROM activity_annotations WHERE activity_id = 1"
        ).fetchone()
        assert row == (1, 1)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE activity_annotations SET include_in_vo2max = 2 WHERE activity_id = 1"
            )


def test_garmin_activity_upsert_does_not_overwrite_local_annotation(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        _insert_activity(conn)
        conn.execute(
            "INSERT INTO activity_annotations "
            "(activity_id, title, notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (
                1,
                "Keep this title",
                "Local note",
                "2026-07-01T00:00:00+00:00",
                "2026-07-01T00:00:00+00:00",
            ),
        )
        upsert_row(
            conn,
            "activities",
            {
                "source": "garmin",
                "source_activity_id": "10001",
                "start_time": "2026-07-01T06:00:00+00:00",
                "sport": "running",
                "raw_json": '{"summaryDTO": {"activityName": "Garmin title"}}',
            },
            ["source", "source_activity_id"],
            Source.API,
        )
        assert conn.execute(
            "SELECT title, notes FROM activity_annotations WHERE activity_id = 1"
        ).fetchone() == ("Keep this title", "Local note")


def test_v11_upgrade_preserves_activity_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    packaged_dir = migrate.MIGRATIONS_DIR
    through_v11 = tmp_path / "through_v11"
    through_v11.mkdir()
    for version, resource in migrate._list_migrations():
        if version <= 11:
            (through_v11 / resource.name).write_text(
                resource.read_text(encoding="utf-8"), encoding="utf-8"
            )

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", through_v11)
    db = tmp_path / "upgrade.db"
    assert apply_migrations(db) == 11
    with sqlite3.connect(db) as conn:
        # v11 still identifies activities by the Garmin column.
        conn.execute(
            "INSERT INTO activities (id, garmin_activity_id, start_time, sport) "
            "VALUES (?, ?, ?, ?)",
            (37, 10_037, "2026-07-01T06:00:00+00:00", "running"),
        )
        before = conn.execute(
            "SELECT id, start_time, sport FROM activities"
        ).fetchall()

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", packaged_dir)
    assert apply_migrations(db) == migrate.required_schema_version()
    with sqlite3.connect(db) as conn:
        after = conn.execute(
            "SELECT id, start_time, sport FROM activities"
        ).fetchall()
        identity = conn.execute(
            "SELECT source, source_activity_id FROM activities"
        ).fetchone()

    # Row ids survive the migration 025 table rebuild, which is what the
    # eighteen child tables' foreign keys depend on.
    assert after == before
    # ... and the Garmin id is carried across as a provider identity, as text.
    assert identity == ("garmin", "10037")
