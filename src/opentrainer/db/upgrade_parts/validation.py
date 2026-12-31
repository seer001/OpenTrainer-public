"""Read-only validation and fingerprinting for database upgrades."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

from opentrainer.analysis import constants as C
from opentrainer.config import Config
from opentrainer.db import analysis_snapshots as snapshot_repo
from opentrainer.db.migrate import required_schema_version
from opentrainer.db.upgrade_parts.models import SourceFingerprint

CORE_TABLES = (
    "activities",
    "daily_wellness",
    "hrv_nightly",
    "training_status_daily",
    "activity_analysis",
    "daily_analysis",
    "analysis_invalidations",
)


def sha256_file(path: Path) -> str:
    """Return a streaming SHA-256 digest for ``path``."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stable_file_fingerprint(
    path: Path,
    *,
    hash_file: Callable[[Path], str] = sha256_file,
) -> dict[str, int | str] | None:
    """Hash a file only when its identifying stat fields remain stable."""

    try:
        before = path.stat()
    except FileNotFoundError:
        return None
    digest = hash_file(path)
    try:
        after = path.stat()
    except FileNotFoundError as exc:
        raise RuntimeError(f"source file disappeared while fingerprinting: {path}") from exc
    before_state = (before.st_size, before.st_mtime_ns, before.st_ino)
    after_state = (after.st_size, after.st_mtime_ns, after.st_ino)
    if before_state != after_state:
        raise RuntimeError(f"source file changed while fingerprinting: {path}")
    return {
        "size": after.st_size,
        "mtime_ns": after.st_mtime_ns,
        "inode": after.st_ino,
        "sha256": digest,
    }


def source_fingerprint(
    config: Config,
    *,
    fingerprint_file: Callable[[Path], dict[str, int | str] | None] = (
        stable_file_fingerprint
    ),
) -> SourceFingerprint:
    """Fingerprint source files using reads only; never open SQLite itself."""

    bundle = {
        "database": fingerprint_file(config.db_path),
        "wal": fingerprint_file(Path(f"{config.db_path}-wal")),
        "shm": fingerprint_file(Path(f"{config.db_path}-shm")),
    }
    raw_digest = hashlib.sha256()
    raw_count = 0
    raw_bytes = 0
    if config.raw_dir.is_dir():
        entries = sorted(config.raw_dir.rglob("*"), key=lambda path: path.as_posix())
        for path in entries:
            if path.is_symlink():
                raise ValueError(f"raw source contains an unsupported symlink: {path}")
            if not path.is_file():
                continue
            evidence = fingerprint_file(path)
            if evidence is None:
                raise RuntimeError(f"raw source disappeared while fingerprinting: {path}")
            relative = path.relative_to(config.raw_dir).as_posix()
            raw_digest.update(relative.encode("utf-8"))
            raw_digest.update(b"\0")
            raw_digest.update(str(evidence["size"]).encode("ascii"))
            raw_digest.update(b"\0")
            raw_digest.update(str(evidence["mtime_ns"]).encode("ascii"))
            raw_digest.update(b"\0")
            raw_digest.update(str(evidence["sha256"]).encode("ascii"))
            raw_digest.update(b"\0")
            raw_count += 1
            raw_bytes += int(evidence["size"])
    return SourceFingerprint(
        db_bundle=bundle,
        raw_exists=config.raw_dir.is_dir(),
        raw_file_count=raw_count,
        raw_bytes=raw_bytes,
        raw_sha256=raw_digest.hexdigest(),
    )


def database_validation(db_path: Path) -> tuple[dict[str, Any], dict[str, int]]:
    """Return SQLite integrity/FK evidence and core-table row counts."""

    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        integrity_row = conn.execute("PRAGMA integrity_check").fetchone()
        integrity = str(integrity_row[0]) if integrity_row is not None else "missing"
        foreign_keys = [list(row) for row in conn.execute("PRAGMA foreign_key_check")]
        available = {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        counts = {
            table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in CORE_TABLES
            if table in available
        }
    return (
        {
            "integrity_check": integrity,
            "foreign_key_violations": foreign_keys,
        },
        counts,
    )


def freshness(db_path: Path, as_of: date) -> dict[str, Any]:
    """Evaluate analysis snapshots at the current algorithm version."""

    with closing(sqlite3.connect(db_path)) as conn, conn:
        return snapshot_repo.snapshot_freshness(
            conn,
            algorithm_version=C.CURRENT_ALGORITHM_VERSION,
            to_date=as_of,
            include_daily=True,
            include_activity=True,
        )


def api_smoke(config: Config, as_of: date) -> dict[str, str]:
    """Exercise system health and dashboard reads against a candidate."""

    # Import lazily so the core backup path does not require the API at import
    # time and installed-wheel smoke exercises the same modules as production.
    from opentrainer.api.routers.system import _analysis_state, _database_state
    from opentrainer.api.services.analysis import dashboard

    readable, schema_version = _database_state(config)
    analysis_status, _reasons, _latest = _analysis_state(
        config,
        readable=readable,
        schema_version=schema_version,
        requested_date=as_of,
    )
    health = (
        "ok"
        if readable
        and schema_version == required_schema_version()
        and analysis_status == "current"
        else "degraded"
    )
    dashboard(config, to_date=as_of)
    return {"health": health, "dashboard": "ok"}


def running_sync(db_path: Path) -> bool:
    """Return whether the source backup contains an unfinished sync run."""

    with closing(sqlite3.connect(db_path)) as conn, conn:
        table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sync_runs'"
        ).fetchone()
        if table is None:
            return False
        return (
            conn.execute("SELECT 1 FROM sync_runs WHERE status = 'running' LIMIT 1").fetchone()
            is not None
        )


def paths_overlap(first: Path, second: Path) -> bool:
    """Return whether two paths contain or equal one another."""

    first_resolved = first.resolve()
    second_resolved = second.resolve()
    return (
        first_resolved == second_resolved
        or first_resolved in second_resolved.parents
        or second_resolved in first_resolved.parents
    )
