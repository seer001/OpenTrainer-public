"""Compatibility facade for WAL-safe, rehearsed database upgrades.

The implementation is split into validation, rehearsal, and cutover domains.
This module deliberately retains every former public and private entry point:
callers and tests can continue importing or monkeypatching
``opentrainer.db.upgrade`` without depending on the internal package.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import IO, Any

from opentrainer.analysis.rebuild import RebuildReport, run_rebuild
from opentrainer.config import Config
from opentrainer.db.coordination import maintenance_lock
from opentrainer.db.migrate import (
    apply_migrations,
    current_version,
    required_schema_version,
)
from opentrainer.db.upgrade_parts import cutover as _cutover
from opentrainer.db.upgrade_parts import rehearsal as _rehearsal
from opentrainer.db.upgrade_parts import validation as _validation
from opentrainer.db.upgrade_parts.models import (
    BackupPair,
    CopyRehearsalEvidence,
    RehearsalReport,
    SourceFingerprint,
    UpgradeReport,
)

# Retained for private-import compatibility. The canonical value now lives in
# the validation domain.
_CORE_TABLES = _validation.CORE_TABLES


def sha256_file(path: Path) -> str:
    """Return a streaming SHA-256 digest for ``path``."""

    return _validation.sha256_file(path)


def _stable_file_fingerprint(path: Path) -> dict[str, int | str] | None:
    return _validation.stable_file_fingerprint(path, hash_file=sha256_file)


def source_fingerprint(config: Config) -> SourceFingerprint:
    """Fingerprint source files using reads only; never open SQLite itself."""

    return _validation.source_fingerprint(
        config,
        fingerprint_file=_stable_file_fingerprint,
    )


def _private_file(path: Path) -> None:
    _rehearsal.private_file(path)


def _database_validation(db_path: Path) -> tuple[dict[str, Any], dict[str, int]]:
    return _validation.database_validation(db_path)


def _online_sqlite_backup(source_path: Path, destination_path: Path) -> None:
    return _rehearsal.online_sqlite_backup(
        source_path,
        destination_path,
        hash_file=sha256_file,
        make_private=_private_file,
    )


def _archive_raw(raw_dir: Path, destination_path: Path) -> None:
    return _rehearsal.archive_raw(
        raw_dir,
        destination_path,
        make_private=_private_file,
    )


def create_paired_backup(
    config: Config,
    backup_dir: Path,
    *,
    timestamp: str | None = None,
) -> BackupPair:
    """Create and validate one private WAL-safe DB/raw backup pair."""

    return _rehearsal.create_paired_backup(
        config,
        backup_dir,
        timestamp=timestamp,
        online_backup=_online_sqlite_backup,
        raw_archiver=_archive_raw,
        database_validation=_database_validation,
        schema_version=current_version,
        hash_file=sha256_file,
        make_private=_private_file,
    )


def _copy_member(source: IO[bytes], destination: Path) -> None:
    _rehearsal.copy_member(source, destination)


def _restore_raw(archive_path: Path, destination: Path) -> Path:
    return _rehearsal.restore_raw(
        archive_path,
        destination,
        member_copier=_copy_member,
    )


def _candidate_config(
    config: Config,
    *,
    db_path: Path,
    raw_dir: Path,
) -> Config:
    return _rehearsal.candidate_config(config, db_path=db_path, raw_dir=raw_dir)


def _freshness(db_path: Path, as_of: date) -> dict[str, Any]:
    return _validation.freshness(db_path, as_of)


def _api_smoke(config: Config, as_of: date) -> dict[str, str]:
    return _validation.api_smoke(config, as_of)


def _rollback_smoke(backup: BackupPair, directory: Path) -> bool:
    return _rehearsal.rollback_smoke(
        backup,
        directory,
        raw_restorer=_restore_raw,
        database_validation=_database_validation,
        hash_file=sha256_file,
    )


def _prepare_candidate(
    config: Config,
    backup: BackupPair,
    *,
    candidate_db: Path,
    workspace: Path,
    as_of: date,
) -> tuple[RebuildReport, dict[str, Any], dict[str, str], dict[str, int]]:
    return _rehearsal.prepare_candidate(
        config,
        backup,
        candidate_db=candidate_db,
        workspace=workspace,
        as_of=as_of,
        raw_restorer=_restore_raw,
        config_builder=_candidate_config,
        checkpoint=_checkpoint_candidate,
        database_validation=_database_validation,
        freshness_check=_freshness,
        api_smoke_check=_api_smoke,
        make_private=_private_file,
        migrate_candidate=apply_migrations,
        required_schema=required_schema_version,
        rebuild_analysis=run_rebuild,
    )


def _running_sync(db_path: Path) -> bool:
    return _validation.running_sync(db_path)


def _rehearse(
    config: Config,
    backup: BackupPair,
    *,
    as_of: date,
) -> RehearsalReport:
    return _rehearsal.rehearse(
        config,
        backup,
        as_of=as_of,
        prepare=_prepare_candidate,
        database_validation=_database_validation,
        rollback_check=_rollback_smoke,
        schema_version=current_version,
    )


def _checkpoint_candidate(candidate: Path) -> None:
    _cutover.checkpoint_candidate(candidate)


def _atomic_cutover(target: Path, candidate: Path) -> None:
    _cutover.atomic_cutover(
        target,
        candidate,
        checkpoint=_checkpoint_candidate,
        make_private=_private_file,
    )


def upgrade_database(
    config: Config,
    *,
    backup_dir: Path,
    dry_run: bool = True,
    rebuild: bool = False,
    as_of: date | None = None,
    timestamp: str | None = None,
) -> UpgradeReport:
    """Back up, rehearse, and optionally cut over a database upgrade.

    ``dry_run=False`` is intentionally insufficient by itself: callers must
    also pass ``rebuild=True`` to acknowledge that analysis snapshots will be
    rebuilt in the verified candidate before replacement.
    """

    return _cutover.upgrade_database(
        config,
        backup_dir=backup_dir,
        dry_run=dry_run,
        rebuild=rebuild,
        as_of=as_of,
        timestamp=timestamp,
        lock=maintenance_lock,
        schema_version=current_version,
        required_schema=required_schema_version,
        backup_builder=create_paired_backup,
        has_running_sync=_running_sync,
        rehearse=_rehearse,
        prepare=_prepare_candidate,
        cutover=_atomic_cutover,
        database_validation=_database_validation,
    )


def _paths_overlap(first: Path, second: Path) -> bool:
    return _validation.paths_overlap(first, second)


def rehearse_upgrade_from_source_copy(
    config: Config,
    *,
    workspace: Path,
    as_of: date,
    timestamp: str | None = None,
) -> CopyRehearsalEvidence:
    """Rehearse from a WAL-safe copy without creating a source-side lock file.

    The configured DB, its SQLite sidecars, and the raw tree are content
    fingerprinted before and after. The source DB is opened only as an ordinary
    file by :func:`_online_sqlite_backup`; every SQLite connection, maintenance
    lock, migration, rebuild, API smoke, and rollback restore is confined to
    ``workspace``.
    """

    return _rehearsal.rehearse_from_source_copy(
        config,
        workspace=workspace,
        as_of=as_of,
        timestamp=timestamp,
        paths_overlap=_paths_overlap,
        fingerprint_source=source_fingerprint,
        online_backup=_online_sqlite_backup,
        hash_file=sha256_file,
        config_builder=_candidate_config,
        upgrade=upgrade_database,
    )


def report_as_dict(report: UpgradeReport) -> dict[str, Any]:
    """Return a JSON-safe representation for CLI and diagnostic output."""

    return asdict(report)
