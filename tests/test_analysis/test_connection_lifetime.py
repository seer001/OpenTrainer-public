"""SQLite connections must be closed, not left to refcounting.

`sqlite3.Connection.__exit__` ends the transaction; it does not close the
connection. On POSIX an open handle is harmless — you can even delete the file
underneath it — so this class of bug is invisible there. On Windows an open
handle blocks deleting or replacing the file, which is how backup verification
and upgrade rehearsal failed on the Windows CI job.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from opentrainer.analysis import db
from opentrainer.config import Config
from opentrainer.db.migrate import apply_migrations


def test_connect_closes_the_connection_on_exit(cfg: Config):
    with db.connect(cfg) as conn:
        conn.execute("SELECT 1")

    # A closed connection refuses to work; an open one would answer.
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_connect_still_commits_on_success(cfg: Config):
    with db.connect(cfg) as conn:
        conn.execute("INSERT INTO daily_notes (date, note, updated_at) VALUES (?, ?, ?)",
                     ("2026-08-25", "kept", "2026-08-25T00:00:00+00:00"))

    with db.connect(cfg) as conn:
        assert conn.execute("SELECT note FROM daily_notes").fetchone() == ("kept",)


def test_connect_rolls_back_on_error(cfg: Config):
    with pytest.raises(RuntimeError), db.connect(cfg) as conn:
        conn.execute("INSERT INTO daily_notes (date, note, updated_at) VALUES (?, ?, ?)",
                     ("2026-08-25", "discarded", "2026-08-25T00:00:00+00:00"))
        raise RuntimeError("boom")

    with db.connect(cfg) as conn:
        assert conn.execute("SELECT count(*) FROM daily_notes").fetchone() == (0,)


def test_open_connection_hands_the_caller_the_lifetime(cfg: Config):
    """The raw opener exists for callers that manage BEGIN IMMEDIATE themselves."""
    conn = db.open_connection(cfg)
    try:
        assert conn.execute("SELECT 1").fetchone() == (1,)
    finally:
        conn.close()


def test_a_verified_database_file_can_be_replaced_afterwards(tmp_path: Path):
    """The Windows failure in one assertion: an open handle blocks replacement.

    This passes on POSIX whether or not the connection was closed, so it is
    written to fail loudly on Windows rather than to prove anything here.
    """
    from opentrainer.db.upgrade_parts.validation import database_validation

    candidate = tmp_path / "candidate.db"
    apply_migrations(candidate)

    validation, _counts = database_validation(candidate)
    assert validation["integrity_check"] == "ok"

    # Replacing the file is what backup verification does when its temporary
    # directory is cleaned up.
    replacement = tmp_path / "replacement.db"
    apply_migrations(replacement)
    candidate.unlink()
    replacement.replace(candidate)
    assert candidate.is_file()
