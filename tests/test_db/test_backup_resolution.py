"""Where a backup goes, and how that resolution degrades.

Resolving the destination must never be the thing that stops a backup. A
database that is missing, unreadable, or holding a preference document written
by a future version is exactly when a backup matters most, so every failure
here has to fall through to "nothing configured" rather than raise.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from opentrainer.config import AthleteConfig, Config
from opentrainer.db.migrate import apply_migrations
from opentrainer.db.restore import (
    configured_backup_directories,
    resolve_backup_directory,
    stored_backup_preference,
)


def _config(tmp_path: Path, *, backup_dir: Path | None = None) -> Config:
    data = tmp_path / "data"
    (data / "raw").mkdir(parents=True, exist_ok=True)
    return Config(
        config_path=tmp_path / "config.toml",
        data_dir=data,
        db_path=data / "tracker.db",
        raw_dir=data / "raw",
        log_dir=data / "logs",
        garmin_email="test@example.com",
        backfill_since=date(2026, 1, 1),
        daily_overlap_days=1,
        fit_mount_candidates=[],
        athlete=AthleteConfig(),
        backup_dir=backup_dir,
    )


def _store(config: Config, value_json: str) -> None:
    with closing(sqlite3.connect(config.db_path)) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO app_preferences "
            "(key, value_json, schema_version, updated_at) "
            "VALUES ('backup', ?, 1, '2026-08-26T00:00:00+08:00')",
            (value_json,),
        )


def test_config_file_wins_when_nothing_is_stored(tmp_path: Path) -> None:
    declared = tmp_path / "declared-in-config"
    config = _config(tmp_path, backup_dir=declared)
    apply_migrations(config.db_path)

    assert resolve_backup_directory(config) == (declared, "config_file")


def test_the_conventional_location_is_the_last_resort(tmp_path: Path) -> None:
    config = _config(tmp_path)
    apply_migrations(config.db_path)

    assert resolve_backup_directory(config) == (config.data_dir / "backups", "default")


def test_a_missing_database_resolves_instead_of_raising(tmp_path: Path) -> None:
    # `init` has not run yet. Asking where a backup would go must still answer.
    config = _config(tmp_path)
    assert not config.db_path.exists()

    assert stored_backup_preference(config) == (None, None)
    assert resolve_backup_directory(config) == (config.data_dir / "backups", "default")


def test_an_unreadable_database_resolves_instead_of_raising(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.db_path.write_bytes(b"this is not a sqlite database")

    assert stored_backup_preference(config) == (None, None)
    assert resolve_backup_directory(config)[1] == "default"


@pytest.mark.parametrize(
    "stored",
    [
        "{not json at all",
        '["a", "list", "not", "a", "document"]',
        '"a bare string"',
        "null",
    ],
)
def test_an_unusable_preference_document_is_ignored(tmp_path: Path, stored: str) -> None:
    config = _config(tmp_path)
    apply_migrations(config.db_path)
    _store(config, stored)

    assert stored_backup_preference(config) == (None, None)


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        ({"directory": "", "keep": 8}, (None, 8)),
        ({"directory": "   ", "keep": 8}, (None, 8)),
        ({"directory": 42, "keep": 8}, (None, 8)),
        ({"directory": "/tmp/x", "keep": "eight"}, ("/tmp/x", None)),
        # True is an int in Python, and a retention count of "True" is nonsense.
        ({"directory": "/tmp/x", "keep": True}, ("/tmp/x", None)),
        ({}, (None, None)),
    ],
)
def test_individual_fields_degrade_without_taking_the_rest_down(
    tmp_path: Path, document: dict[str, object], expected: tuple[str | None, int | None]
) -> None:
    config = _config(tmp_path)
    apply_migrations(config.db_path)
    _store(config, json.dumps(document))

    assert stored_backup_preference(config) == expected


def test_the_stored_directory_joins_the_search_order(tmp_path: Path) -> None:
    # Somewhere to look for existing backups, not only somewhere to write them:
    # a directory chosen in the interface has to be searched too, or the
    # dashboard would report the newest backup as missing right after making it.
    stored = tmp_path / "chosen"
    config = _config(tmp_path)
    apply_migrations(config.db_path)
    _store(config, json.dumps({"directory": str(stored), "keep": 8}))

    assert stored.resolve() in configured_backup_directories(config)
