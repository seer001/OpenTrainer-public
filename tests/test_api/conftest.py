"""Synthetic API test configuration."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from opentrainer.config import Config, load_config
from opentrainer.db.migrate import (
    apply_migrations,
    required_schema_version,
)


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    db = tmp_path / "data" / "tracker.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    apply_migrations(db)
    config_file = tmp_path / "config.toml"
    config_file.write_text(
        f"""
[paths]
data_dir = "{tmp_path.as_posix()}/data"
db_path = "{db.as_posix()}"
raw_dir = "{tmp_path.as_posix()}/data/raw"
log_dir = "{tmp_path.as_posix()}/data/logs"

[garmin]
email = "user@example.com"

[sync]
backfill_since = "2026-01-01"
daily_overlap_days = 1

[fit]
mount_candidates = ["/Volumes/GARMIN"]
"""
    )
    return load_config(config_file)


@pytest.fixture
def older_schema_cfg(cfg: Config) -> Config:
    """A structurally complete DB whose recorded schema is one release behind."""

    head = required_schema_version()
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("DELETE FROM schema_version WHERE version = ?", (head,))
    return cfg


@pytest.fixture
def newer_schema_cfg(cfg: Config) -> Config:
    """A DB produced by an application newer than the package under test."""

    head = required_schema_version()
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
            (head + 1, "2026-07-25T00:00:00+00:00"),
        )
    return cfg
