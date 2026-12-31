"""Atomic database cutover primitives."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, closing
from datetime import date, datetime
from pathlib import Path

from opentrainer.analysis.rebuild import RebuildReport
from opentrainer.config import Config
from opentrainer.db.upgrade_parts.models import (
    BackupPair,
    RehearsalReport,
    UpgradeReport,
)

DatabaseValidation = Callable[[Path], tuple[dict[str, object], dict[str, int]]]


def checkpoint_candidate(candidate: Path) -> None:
    """Make a candidate self-contained before atomic replacement."""

    with closing(sqlite3.connect(candidate)) as conn, conn:
        row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if row is not None and int(row[0]) != 0:
            raise sqlite3.OperationalError(f"candidate WAL checkpoint was busy: {row}")


def atomic_cutover(
    target: Path,
    candidate: Path,
    *,
    checkpoint: Callable[[Path], None],
    make_private: Callable[[Path], None],
) -> None:
    """Replace ``target`` with a verified candidate on the same volume."""

    checkpoint(candidate)
    # Stale sidecars belong to the old inode and must never be replayed against
    # the verified replacement.  This path is reached only by an explicitly
    # approved, non-dry-run upgrade while the maintenance lock is held.
    for suffix in ("-wal", "-shm"):
        Path(f"{target}{suffix}").unlink(missing_ok=True)
    os.replace(candidate, target)
    make_private(target)


def upgrade_database(
    config: Config,
    *,
    backup_dir: Path,
    dry_run: bool,
    rebuild: bool,
    as_of: date | None,
    timestamp: str | None,
    lock: Callable[[Path], AbstractContextManager[None]],
    schema_version: Callable[[Path], int],
    required_schema: Callable[[], int],
    backup_builder: Callable[..., BackupPair],
    has_running_sync: Callable[[Path], bool],
    rehearse: Callable[..., RehearsalReport],
    prepare: Callable[
        ...,
        tuple[RebuildReport, dict[str, object], dict[str, str], dict[str, int]],
    ],
    cutover: Callable[[Path, Path], None],
    database_validation: DatabaseValidation,
) -> UpgradeReport:
    """Back up, rehearse, and optionally install a verified candidate."""

    resolved_as_of = as_of or datetime.now().astimezone().date()
    if not dry_run and not rebuild:
        raise ValueError("cutover requires rebuild=True")

    with lock(config.db_path):
        schema_before = schema_version(config.db_path)
        head = required_schema()
        if schema_before > head:
            raise RuntimeError(
                f"database schema is newer than this package ({schema_before} > {head})"
            )
        backup = backup_builder(config, backup_dir, timestamp=timestamp)
        if has_running_sync(backup.db_path):
            raise RuntimeError("database reports an unfinished sync run")
        rehearsal = rehearse(config, backup, as_of=resolved_as_of)
        if dry_run:
            return UpgradeReport(
                dry_run=True,
                target_changed=False,
                schema_before=schema_before,
                schema_after=schema_version(config.db_path),
                backup=backup,
                rehearsal=rehearsal,
            )

        config.db_path.parent.mkdir(parents=True, exist_ok=True)
        candidate = config.db_path.parent / (
            f".{config.db_path.name}.upgrade-{uuid.uuid4().hex}.db"
        )
        cutover_attempted = False
        try:
            with tempfile.TemporaryDirectory(prefix="opentrainer-cutover-") as temp:
                prepare(
                    config,
                    backup,
                    candidate_db=candidate,
                    workspace=Path(temp),
                    as_of=resolved_as_of,
                )
            cutover_attempted = True
            cutover(config.db_path, candidate)
        except Exception as cutover_error:
            if cutover_attempted:
                _restore_paired_backup(
                    config.db_path,
                    backup,
                    cutover=cutover,
                    database_validation=database_validation,
                    cause=cutover_error,
                )
            raise
        finally:
            candidate.unlink(missing_ok=True)
            Path(f"{candidate}-wal").unlink(missing_ok=True)
            Path(f"{candidate}-shm").unlink(missing_ok=True)

        try:
            post_validation, _ = database_validation(config.db_path)
            if post_validation["integrity_check"] != "ok" or post_validation[
                "foreign_key_violations"
            ]:
                raise RuntimeError("post-cutover database validation failed")
        except Exception as validation_error:
            _restore_paired_backup(
                config.db_path,
                backup,
                cutover=cutover,
                database_validation=database_validation,
                cause=validation_error,
            )
            raise RuntimeError(
                "post-cutover database validation failed; "
                "the paired backup was restored automatically"
            ) from validation_error
        return UpgradeReport(
            dry_run=False,
            target_changed=True,
            schema_before=schema_before,
            schema_after=schema_version(config.db_path),
            backup=backup,
            rehearsal=rehearsal,
        )


def _restore_paired_backup(
    target: Path,
    backup: BackupPair,
    *,
    cutover: Callable[[Path, Path], None],
    database_validation: DatabaseValidation,
    cause: Exception,
) -> None:
    """Atomically restore and validate the pre-cutover database copy."""

    rollback_candidate = target.parent / (
        f".{target.name}.rollback-{uuid.uuid4().hex}.db"
    )
    try:
        shutil.copy2(backup.db_path, rollback_candidate)
        cutover(target, rollback_candidate)
        validation, _ = database_validation(target)
        if validation["integrity_check"] != "ok" or validation[
            "foreign_key_violations"
        ]:
            raise RuntimeError("restored paired backup did not validate")
    except Exception as rollback_error:
        raise RuntimeError(
            "database cutover failed and automatic paired-backup restore also failed: "
            f"{rollback_error}"
        ) from cause
    finally:
        rollback_candidate.unlink(missing_ok=True)
        Path(f"{rollback_candidate}-wal").unlink(missing_ok=True)
        Path(f"{rollback_candidate}-shm").unlink(missing_ok=True)
