"""Shared fixtures for analysis tests: a migrated tmp DB + Config."""

from __future__ import annotations

from pathlib import Path

import pytest

from opentrainer.config import Config, load_config
from opentrainer.db.migrate import apply_migrations

_CONFIG_BODY = """
[paths]
data_dir = "{base}/data"
db_path = "{db}"
raw_dir = "{base}/data/raw"
log_dir = "{base}/data/logs"

[garmin]
email = "user@example.com"

[sync]
backfill_since = "2020-01-01"
daily_overlap_days = 3

[fit]
mount_candidates = ["/Volumes/GARMIN"]
"""


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    db = tmp_path / "data" / "tracker.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    apply_migrations(db)
    cfg_file = tmp_path / "config.toml"
    # as_posix(): a Windows path in a double-quoted TOML string turns its
    # backslashes into escape sequences. Forward slashes are valid on Windows
    # and unambiguous in TOML.
    cfg_file.write_text(
        _CONFIG_BODY.format(base=tmp_path.as_posix(), db=db.as_posix()),
        encoding="utf-8",
    )
    return load_config(cfg_file)
