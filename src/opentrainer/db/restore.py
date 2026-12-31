"""Manifest-driven paired-backup verification and fail-safe restoration."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from opentrainer.config import Config
from opentrainer.db.coordination import maintenance_lock
from opentrainer.db.migrate import (
    current_version,
    readonly_connection,
    required_schema_version,
)
from opentrainer.db.upgrade import (
    BackupPair,
    _atomic_cutover,
    _database_validation,
    _restore_raw,
    create_paired_backup,
    sha256_file,
)


@dataclass(frozen=True)
class VerifiedBackup:
    manifest_path: Path
    timestamp: str
    db_path: Path
    raw_path: Path
    schema_version: int
    counts: dict[str, int]
    raw_member_count: int
    restore_smoke: bool


@dataclass(frozen=True)
class RestoreReport:
    applied: bool
    verification: VerifiedBackup
    safety_backup: BackupPair | None


def _load_manifest(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid backup manifest: {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("backup manifest root must be an object")
    return payload


def _manifest_sibling(manifest_path: Path, name: object, label: str) -> Path:
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ValueError(f"manifest {label} name must be a sibling filename")
    parent = manifest_path.resolve().parent
    sibling = parent / name
    if sibling.is_symlink() or not sibling.is_file():
        raise ValueError(f"manifest {label} file is missing or unsafe: {sibling}")
    candidate = sibling.resolve()
    if candidate.parent != parent:
        raise ValueError(f"manifest {label} path escapes its backup directory")
    return candidate


def _safe_tar_members(path: Path) -> int:
    count = 0
    try:
        with tarfile.open(path, "r:gz") as archive:
            for member in archive.getmembers():
                name = PurePosixPath(member.name)
                if name.is_absolute() or ".." in name.parts:
                    raise ValueError(f"unsafe raw archive path: {member.name}")
                if not name.parts or name.parts[0] != "raw":
                    raise ValueError(
                        f"raw archive member is outside the raw root: {member.name}"
                    )
                if member.issym() or member.islnk() or member.isdev():
                    raise ValueError(f"unsafe raw archive member: {member.name}")
                if not member.isdir() and not member.isfile():
                    raise ValueError(
                        f"unsupported raw archive member: {member.name}"
                    )
                count += 1
    except (OSError, tarfile.TarError) as exc:
        raise ValueError(f"raw archive is unreadable: {path}: {exc}") from exc
    return count


def stored_backup_preference(config: Config) -> tuple[str | None, int | None]:
    """Read the saved backup directory and retention, tolerating any failure.

    Read without going through the analysis layer: this module sits underneath
    it, and resolving where a backup goes must not depend on the analysis stack
    being importable or the schema being current. A database that cannot be
    read yet is exactly when a backup matters most, so every failure here
    degrades to "nothing configured".

    ``readonly_connection`` rather than a plain connect: on a WAL database even
    opening a normal connection touches the -wal and -shm sidecars, and the
    installer's runtime verifier asserts that reading configuration mutates
    nothing.
    """

    if not config.db_path.is_file():
        return None, None
    try:
        with readonly_connection(config.db_path) as conn:
            row = conn.execute(
                "SELECT value_json FROM app_preferences WHERE key = 'backup'"
            ).fetchone()
    except sqlite3.Error:
        return None, None
    if row is None:
        return None, None
    try:
        document = json.loads(row[0])
    except (TypeError, json.JSONDecodeError):
        return None, None
    if not isinstance(document, dict):
        return None, None
    directory = document.get("directory")
    keep = document.get("keep")
    return (
        directory if isinstance(directory, str) and directory.strip() else None,
        keep if isinstance(keep, int) and not isinstance(keep, bool) else None,
    )


def resolve_backup_directory(config: Config) -> tuple[Path, str]:
    """Where a new backup should be written, and which source decided that.

    The source is returned because the settings page shows it. Someone who sets
    a path in the interface and then sees backups appear elsewhere needs to be
    told that an environment variable or an installed job's ``--out`` is
    winning, rather than concluding the setting is broken.
    """

    environment = os.environ.get("OPENTRAINER_BACKUP_DIR")
    if environment:
        return Path(environment).expanduser(), "environment"
    stored, _keep = stored_backup_preference(config)
    if stored:
        return Path(stored).expanduser(), "settings"
    if config.backup_dir is not None:
        return config.backup_dir, "config_file"
    return config.data_dir / "backups", "default"


def configured_backup_directories(
    config: Config,
    *,
    additional: tuple[Path, ...] = (),
) -> list[Path]:
    """Return the declared and conventional paired-backup locations.

    ``OPENTRAINER_BACKUP_DIR`` is intentionally consulted here as well as
    by :func:`load_config`: API/doctor tests and embedded callers often build a
    ``Config`` directly.  Explicit locations (for example a launchd backup
    job's ``--out`` value) have highest precedence.
    """

    candidates: list[Path] = list(additional)
    environment = os.environ.get("OPENTRAINER_BACKUP_DIR")
    if environment:
        candidates.append(Path(environment).expanduser())
    stored, _keep = stored_backup_preference(config)
    if stored:
        candidates.append(Path(stored).expanduser())
    if config.backup_dir is not None:
        candidates.append(config.backup_dir)
    candidates.extend(
        (
            config.data_dir / "backups",
            config.data_dir.parent / "backups",
        )
    )

    unique: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.expanduser().resolve(strict=False)
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


def complete_backup_manifests(directory: Path) -> list[Path]:
    """Return manifests that currently have both declared, safe siblings."""

    complete: list[Path] = []
    if not directory.is_dir():
        return complete
    for manifest_path in directory.glob("manifest-*.json"):
        if manifest_path.is_symlink() or not manifest_path.is_file():
            continue
        try:
            manifest = _load_manifest(manifest_path)
            db_meta = manifest.get("db")
            raw_meta = manifest.get("raw")
            if not isinstance(db_meta, dict) or not isinstance(raw_meta, dict):
                continue
            if not isinstance(manifest.get("timestamp"), str):
                continue
            for metadata, label in ((db_meta, "db"), (raw_meta, "raw")):
                checksum = metadata.get("sha256")
                if not isinstance(checksum, str) or len(checksum) != 64:
                    raise ValueError(f"manifest {label} SHA-256 is invalid")
                _manifest_sibling(manifest_path, metadata.get("name"), label)
        except (OSError, TypeError, ValueError):
            continue
        complete.append(manifest_path.resolve())
    return sorted(complete, key=lambda path: (path.name, str(path)))


def latest_complete_backup_manifest(directories: list[Path]) -> Path | None:
    """Find the newest complete DB/raw/manifest set across known locations."""

    manifests = [
        manifest
        for directory in directories
        for manifest in complete_backup_manifests(directory)
    ]
    return max(manifests, key=lambda path: (path.name, str(path)), default=None)


def verify_backup_manifest(
    manifest_path: Path,
    *,
    restore_smoke: bool = False,
) -> VerifiedBackup:
    """Verify checksums, SQLite integrity/FKs/counts, and raw archive safety."""

    manifest_path = Path(manifest_path)
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError(f"manifest is missing or unsafe: {manifest_path}")
    manifest = _load_manifest(manifest_path)
    timestamp = manifest.get("timestamp")
    if not isinstance(timestamp, str) or not timestamp:
        raise ValueError("manifest timestamp is missing")

    db_meta = manifest.get("db")
    raw_meta = manifest.get("raw")
    if not isinstance(db_meta, dict) or not isinstance(raw_meta, dict):
        raise ValueError("manifest must contain db and raw objects")
    db_path = _manifest_sibling(manifest_path, db_meta.get("name"), "db")
    raw_path = _manifest_sibling(manifest_path, raw_meta.get("name"), "raw")

    for label, path, metadata in (
        ("db", db_path, db_meta),
        ("raw", raw_path, raw_meta),
    ):
        expected = metadata.get("sha256")
        if not isinstance(expected, str) or len(expected) != 64:
            raise ValueError(f"manifest {label} SHA-256 is invalid")
        actual = sha256_file(path)
        if actual != expected:
            raise ValueError(f"{label} checksum mismatch for {path.name}")

    expected_counts = manifest.get("counts")
    if not isinstance(expected_counts, dict) or any(
        not isinstance(key, str) or not isinstance(value, int) or value < 0
        for key, value in expected_counts.items()
    ):
        raise ValueError("manifest counts are invalid")
    raw_member_count = _safe_tar_members(raw_path)

    # A copied backup can retain SQLite's WAL journal-mode header.  Opening
    # that file in place, even for integrity checks, is allowed to create or
    # update ``-wal``/``-shm`` siblings.  All SQLite operations therefore run
    # against a disposable copy; the source backup directory is only read as
    # ordinary bytes and remains byte-for-byte unchanged.
    with tempfile.TemporaryDirectory(prefix="opentrainer-backup-verify-") as temp:
        root = Path(temp)
        candidate = root / "candidate.db"
        shutil.copy2(db_path, candidate)
        validation, counts = _database_validation(candidate)
        if validation["integrity_check"] != "ok":
            raise sqlite3.DatabaseError(
                f"backup integrity check failed: {validation['integrity_check']}"
            )
        if validation["foreign_key_violations"]:
            raise sqlite3.IntegrityError("backup contains foreign-key violations")
        for table, expected in expected_counts.items():
            if counts.get(table) != expected:
                raise ValueError(
                    f"backup row count mismatch for {table}: "
                    f"{counts.get(table, 'missing')} != {expected}"
                )

        schema_version = current_version(candidate)
        if manifest.get("schema_version") != schema_version:
            raise ValueError(
                "backup schema version differs from its manifest "
                f"({schema_version} != {manifest.get('schema_version')})"
            )

        if restore_smoke:
            restored_raw = _restore_raw(raw_path, root / "archive")
            smoke_validation, smoke_counts = _database_validation(candidate)
            if (
                not restored_raw.is_dir()
                or smoke_validation["integrity_check"] != "ok"
                or smoke_validation["foreign_key_violations"]
                or any(smoke_counts.get(table) != value for table, value in counts.items())
            ):
                raise RuntimeError("backup restore smoke validation failed")

    return VerifiedBackup(
        manifest_path=manifest_path.resolve(),
        timestamp=timestamp,
        db_path=db_path,
        raw_path=raw_path,
        schema_version=schema_version,
        counts=counts,
        raw_member_count=raw_member_count,
        restore_smoke=restore_smoke,
    )


def backup_manifests(directory: Path, *, latest: bool) -> list[Path]:
    manifests = sorted(Path(directory).glob("manifest-*.json"))
    if not manifests:
        raise FileNotFoundError(f"no backup manifests found in {directory}")
    return [manifests[-1]] if latest else manifests


def _secure_raw_tree(root: Path) -> None:
    if os.name != "posix":
        return
    for path in [root, *root.rglob("*")]:
        if path.is_symlink():
            raise OSError(f"restored raw tree contains a symbolic link: {path}")
        path.chmod(0o700 if path.is_dir() else 0o600)


def restore_from_manifest(
    config: Config,
    manifest_path: Path,
    *,
    dry_run: bool,
    apply: bool,
    confirm: str | None,
    safety_backup_dir: Path,
) -> RestoreReport:
    """Validate a pair and optionally replace DB/raw with automatic rollback."""

    if dry_run == apply:
        raise ValueError("choose exactly one of dry_run or apply")
    verification = verify_backup_manifest(manifest_path, restore_smoke=True)
    if verification.schema_version > required_schema_version():
        raise RuntimeError(
            "backup schema is newer than this package "
            f"({verification.schema_version} > {required_schema_version()})"
        )
    if dry_run:
        return RestoreReport(
            applied=False,
            verification=verification,
            safety_backup=None,
        )
    if confirm != verification.timestamp:
        raise ValueError(
            f"confirmation must exactly match backup timestamp {verification.timestamp}"
        )

    token = uuid.uuid4().hex
    candidate_db = config.db_path.parent / f".{config.db_path.name}.restore-{token}.db"
    raw_stage = config.raw_dir.parent / f".{config.raw_dir.name}.restore-{token}"
    old_raw = config.raw_dir.parent / f".{config.raw_dir.name}.rollback-{token}"
    rollback_db = config.db_path.parent / f".{config.db_path.name}.rollback-{token}.db"

    with maintenance_lock(config.db_path):
        safety_backup = create_paired_backup(config, safety_backup_dir)
        config.db_path.parent.mkdir(parents=True, exist_ok=True)
        config.raw_dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(verification.db_path, candidate_db)
            if os.name == "posix":
                candidate_db.chmod(0o600)
            restored_raw = _restore_raw(verification.raw_path, raw_stage)
            _secure_raw_tree(restored_raw)
            candidate_validation, candidate_counts = _database_validation(candidate_db)
            if (
                candidate_validation["integrity_check"] != "ok"
                or candidate_validation["foreign_key_violations"]
                or any(
                    candidate_counts.get(table) != value
                    for table, value in verification.counts.items()
                )
            ):
                raise RuntimeError("restore candidate validation failed")
        except BaseException:
            candidate_db.unlink(missing_ok=True)
            Path(f"{candidate_db}-wal").unlink(missing_ok=True)
            Path(f"{candidate_db}-shm").unlink(missing_ok=True)
            if raw_stage.exists():
                shutil.rmtree(raw_stage)
            raise

        moved_old_raw = False
        installed_new_raw = False
        db_cutover_attempted = False
        try:
            if config.raw_dir.exists():
                os.replace(config.raw_dir, old_raw)
                moved_old_raw = True
            os.replace(restored_raw, config.raw_dir)
            installed_new_raw = True
            # ``_atomic_cutover`` removes stale target WAL/SHM files before
            # replacing the main DB. It can therefore mutate the live bundle
            # even when it raises before returning.
            db_cutover_attempted = True
            _atomic_cutover(config.db_path, candidate_db)

            post_validation, post_counts = _database_validation(config.db_path)
            if (
                post_validation["integrity_check"] != "ok"
                or post_validation["foreign_key_violations"]
                or any(
                    post_counts.get(table) != value
                    for table, value in verification.counts.items()
                )
            ):
                raise RuntimeError("post-restore validation failed")
        except BaseException as restore_error:
            rollback_errors: list[str] = []
            if db_cutover_attempted:
                try:
                    shutil.copy2(safety_backup.db_path, rollback_db)
                    _atomic_cutover(config.db_path, rollback_db)
                    rollback_validation, rollback_counts = _database_validation(
                        config.db_path
                    )
                    if (
                        rollback_validation["integrity_check"] != "ok"
                        or rollback_validation["foreign_key_violations"]
                        or any(
                            rollback_counts.get(table) != value
                            for table, value in safety_backup.counts.items()
                        )
                    ):
                        raise RuntimeError(
                            "restored safety database did not validate"
                        )
                except BaseException as rollback_error:
                    rollback_errors.append(f"database: {rollback_error}")
            try:
                if installed_new_raw and config.raw_dir.exists():
                    shutil.rmtree(config.raw_dir)
                if moved_old_raw and old_raw.exists():
                    os.replace(old_raw, config.raw_dir)
            except BaseException as rollback_error:
                rollback_errors.append(f"raw archive: {rollback_error}")
            if rollback_errors:
                raise RuntimeError(
                    "restore failed and automatic rollback was incomplete: "
                    + "; ".join(rollback_errors)
                ) from restore_error
            raise
        finally:
            candidate_db.unlink(missing_ok=True)
            rollback_db.unlink(missing_ok=True)
            Path(f"{candidate_db}-wal").unlink(missing_ok=True)
            Path(f"{candidate_db}-shm").unlink(missing_ok=True)
            if raw_stage.exists():
                shutil.rmtree(raw_stage)

        if old_raw.exists():
            shutil.rmtree(old_raw)

    return RestoreReport(
        applied=True,
        verification=verification,
        safety_backup=safety_backup,
    )
