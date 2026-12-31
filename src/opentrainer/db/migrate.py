"""Schema migration runner.

Forward-only migrations under `migrations/NNN_<desc>.sql`. Tracked in
`schema_version`. Each migration runs in a transaction wrapped here; on
failure the explicit `conn.rollback()` discards partial changes.

Constraints on migration files:
- Must NOT contain `BEGIN` or `COMMIT` — the runner wraps each file.
- Leading `PRAGMA ...;` statements are extracted and run *outside* the
  transaction (SQLite rejects e.g. `PRAGMA journal_mode = WAL` mid-txn).
- Filename: `NNN_<lowercase_snake>.sql`.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

MIGRATIONS_DIR = files("opentrainer.db").joinpath("migrations")
MIGRATION_RE = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")
# Leading PRAGMA statements (one per line, possibly preceded by comments/blanks)
# must run outside the wrapping transaction.
_LEADING_PRAGMA_RE = re.compile(
    r"\A(?:\s*(?:--[^\n]*\n|\s))*"  # leading whitespace / line comments
    r"((?:\s*PRAGMA[^;]+;\s*(?:--[^\n]*\n|\s)*)+)",
    re.IGNORECASE,
)


class MigrationError(RuntimeError):
    """A migration ran but left the database in an unacceptable state."""


class SchemaVersionMismatch(RuntimeError):
    """Base error for a DB/application schema mismatch."""

    def __init__(self, current: int, required: int, message: str) -> None:
        self.current_schema_version = current
        self.required_schema_version = required
        super().__init__(message)


class SchemaUpgradeRequired(SchemaVersionMismatch):
    """Raised when a normal workflow is pointed at an older schema."""

    def __init__(self, current: int, required: int) -> None:
        super().__init__(
            current,
            required,
            "schema upgrade required "
            f"(current={current}, required={required}); run `opentrainer db upgrade`",
        )


class ApplicationUpgradeRequired(SchemaVersionMismatch):
    """Raised when this application is older than the database schema."""

    def __init__(self, current: int, required: int) -> None:
        super().__init__(
            current,
            required,
            "application upgrade required "
            f"(database={current}, application={required}); install a compatible release",
        )


@contextmanager
def _connection(db_path: Path, **kwargs: Any) -> Iterator[sqlite3.Connection]:
    """Manage both SQLite's transaction context and the connection lifetime."""
    conn = sqlite3.connect(db_path, **kwargs)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _split_leading_pragmas(sql: str) -> tuple[list[str], str]:
    """Return (pragma_statements, remaining_sql)."""
    m = _LEADING_PRAGMA_RE.match(sql)
    if not m:
        return [], sql
    block = m.group(1)
    pragmas = [s.strip() for s in block.split(";") if s.strip() and not s.strip().startswith("--")]
    return pragmas, sql[m.end():]


def _list_migrations() -> list[tuple[int, Traversable]]:
    """List SQL migrations from package resources, including installed wheels."""
    out: list[tuple[int, Traversable]] = []
    for p in sorted(MIGRATIONS_DIR.iterdir(), key=lambda resource: resource.name):
        if not p.is_file() or not p.name.endswith(".sql"):
            continue
        m = MIGRATION_RE.match(p.name)
        if not m:
            raise ValueError(f"Bad migration filename: {p.name}")
        out.append((int(m.group(1)), p))
    return out


def required_schema_version() -> int:
    """Return the packaged schema head from the migration resources.

    This is the only schema-head source used by runtime, API, CLI, packaging,
    and tests.  Keeping it resource-derived also makes installed-wheel checks
    verify the files that will actually be applied.
    """

    migrations = _list_migrations()
    return migrations[-1][0] if migrations else 0


@contextmanager
def readonly_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open an existing SQLite file read-only (no create, no write locks).

    Plain ``mode=ro`` still reads un-checkpointed WAL content and honors
    SQLite locking; ``immutable=1`` must NOT be used here because the
    database has live concurrent writers.
    """

    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        yield conn
    finally:
        conn.close()


def _ensure_version_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version ("
        "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )


def _validate_plan_adherence_uniqueness(conn: sqlite3.Connection) -> None:
    """Raise a stable error before v17 creates its partial unique indexes."""

    has_adherence = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'plan_adherence'"
    ).fetchone()
    if has_adherence is None:
        return
    for column in ("plan_workout_id", "activity_id"):
        duplicate = conn.execute(
            f"SELECT {column}, COUNT(*) FROM plan_adherence "
            f"WHERE {column} IS NOT NULL GROUP BY {column} "
            "HAVING COUNT(*) > 1 LIMIT 1"
        ).fetchone()
        if duplicate is not None:
            raise sqlite3.IntegrityError(
                f"duplicate plan adherence for {column}={duplicate[0]}"
            )


def _validate_single_active_plan(conn: sqlite3.Connection) -> None:
    """Fail closed before v22 creates the single-active-plan index.

    Choosing which of multiple existing plans should remain active is a
    product decision.  A migration must not silently archive user data.
    """

    has_plans = conn.execute(
        "SELECT 1 FROM sqlite_master "
        "WHERE type = 'table' AND name = 'training_plans'"
    ).fetchone()
    if has_plans is None:
        return
    active = conn.execute(
        "SELECT COUNT(*), GROUP_CONCAT(id) "
        "FROM training_plans WHERE status = 'active'"
    ).fetchone()
    assert active is not None
    if int(active[0]) > 1:
        raise sqlite3.IntegrityError(
            "multiple active training plans must be resolved before schema v22 "
            f"(plan_ids={active[1]})"
        )


def current_version(db_path: Path) -> int:
    """Read the recorded schema version without mutating filesystem state."""

    if not db_path.is_file():
        return 0
    with readonly_connection(db_path) as conn:
        table = conn.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'schema_version'"
        ).fetchone()
        if table is None:
            return 0
        row = conn.execute(
            "SELECT COALESCE(MAX(version), 0) FROM schema_version"
        ).fetchone()
        assert row is not None
        return int(row[0])


def require_current_schema(db_path: Path) -> int:
    """Fail closed unless ``db_path`` is at the packaged schema head."""

    current = current_version(db_path)
    required = required_schema_version()
    if current < required:
        raise SchemaUpgradeRequired(current, required)
    if current > required:
        raise ApplicationUpgradeRequired(current, required)
    return current


def apply_migrations(db_path: Path) -> int:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Autocommit keeps PRAGMAs outside transactions. Each migration then opens
    # and commits its own explicit transaction via executescript below.
    with _connection(db_path, isolation_level=None) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        _ensure_version_table(conn)
        applied = {
            r[0]
            for r in conn.execute("SELECT version FROM schema_version").fetchall()
        }
        for version, path in _list_migrations():
            if version in applied:
                continue
            sql = path.read_text(encoding="utf-8")
            pragmas, body = _split_leading_pragmas(sql)
            try:
                # PRAGMAs must run outside the transaction (e.g. journal_mode=WAL).
                for pragma in pragmas:
                    conn.execute(pragma)
                if version == 17:
                    _validate_plan_adherence_uniqueness(conn)
                if version == 22:
                    _validate_single_active_plan(conn)
                applied_at = datetime.now(UTC).isoformat()
                quoted_row = conn.execute("SELECT quote(?)", (applied_at,)).fetchone()
                assert quoted_row is not None
                quoted_applied_at = str(quoted_row[0])
                # executescript cannot bind parameters. Both interpolated values
                # are generated here (integer filename version + quoted UTC time).
                # Keeping the body and version INSERT inside one script makes them
                # atomic: either both commit, or the rollback removes both.
                conn.executescript(
                    "BEGIN IMMEDIATE;\n"
                    f"{body.rstrip()}\n"
                    "INSERT INTO schema_version (version, applied_at) "
                    f"VALUES ({version}, {quoted_applied_at});\n"
                    "COMMIT;\n"
                )
                applied.add(version)
            except Exception:
                conn.rollback()
                raise
            # A migration may disable foreign keys to rebuild a table (SQLite
            # cannot drop a UNIQUE column in place, and deferring is not enough
            # to stop ON DELETE CASCADE firing on the parent DROP). Restore
            # enforcement immediately so the setting cannot leak into the next
            # migration, then prove the rebuild left no dangling child rows.
            conn.execute("PRAGMA foreign_keys = ON")
            violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise MigrationError(
                    f"migration {version} left {len(violations)} foreign key "
                    f"violation(s); first: {violations[0]}"
                )
        row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()
        assert row is not None
        return int(row[0])
