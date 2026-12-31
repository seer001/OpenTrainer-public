"""Disposable backup, migration, rebuild, and rollback rehearsals."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import tarfile
import tempfile
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from typing import IO, Any

from opentrainer.analysis.rebuild import RebuildReport
from opentrainer.config import Config
from opentrainer.db.upgrade_parts.models import (
    BackupPair,
    CopyRehearsalEvidence,
    RehearsalReport,
    SourceFingerprint,
    UpgradeReport,
)

DatabaseValidation = Callable[[Path], tuple[dict[str, Any], dict[str, int]]]


def private_file(path: Path) -> None:
    """Limit an upgrade artifact to its owner."""

    os.chmod(path, 0o600)


def online_sqlite_backup(
    source_path: Path,
    destination_path: Path,
    *,
    hash_file: Callable[[Path], str],
    make_private: Callable[[Path], None],
) -> None:
    """Copy a stable DB/WAL bundle without opening the source through SQLite.

    Even a SQLite ``mode=ro`` connection may update the source ``-shm`` file.
    Production backup therefore takes byte-for-byte copies only after proving
    the main DB and WAL were stable across the complete copy interval. SQLite
    then opens that disposable bundle and its online-backup API emits one
    canonical standalone database. A concurrent writer makes the fingerprints
    differ and the operation fails closed after bounded retries.
    """

    def fingerprint(path: Path) -> tuple[int, int, str] | None:
        try:
            stat_result = path.stat()
            return stat_result.st_size, stat_result.st_mtime_ns, hash_file(path)
        except FileNotFoundError:
            return None

    wal_path = Path(f"{source_path}-wal")
    with tempfile.TemporaryDirectory(prefix="opentrainer-backup-") as temp:
        snapshot = Path(temp) / "snapshot.db"
        snapshot_wal = Path(f"{snapshot}-wal")
        stable = False
        for _attempt in range(5):
            snapshot.unlink(missing_ok=True)
            snapshot_wal.unlink(missing_ok=True)
            before = (fingerprint(source_path), fingerprint(wal_path))
            try:
                shutil.copyfile(source_path, snapshot)
                if before[1] is not None:
                    shutil.copyfile(wal_path, snapshot_wal)
            except FileNotFoundError:
                continue
            after = (fingerprint(source_path), fingerprint(wal_path))
            if before == after:
                stable = True
                break
        if not stable:
            raise RuntimeError("database or WAL changed during backup; retry when sync is idle")

        source = sqlite3.connect(snapshot)
        destination = sqlite3.connect(destination_path)
        try:
            source.execute("PRAGMA query_only = ON")
            source.backup(destination)
        finally:
            destination.close()
            source.close()
    make_private(destination_path)


def archive_raw(
    raw_dir: Path,
    destination_path: Path,
    *,
    make_private: Callable[[Path], None],
) -> None:
    """Archive the complete raw tree, including an explicit empty root."""

    if raw_dir.is_symlink():
        raise OSError(f"raw archive root must not be a symbolic link: {raw_dir}")
    if raw_dir.exists() and not raw_dir.is_dir():
        raise OSError(f"raw archive root is not a directory: {raw_dir}")

    with tarfile.open(destination_path, "x:gz") as archive:
        if raw_dir.is_dir():
            entries = [raw_dir, *sorted(raw_dir.rglob("*"))]
            for path in entries:
                metadata = path.lstat()
                relative = path.relative_to(raw_dir)
                archive_name = (
                    "raw"
                    if not relative.parts
                    else f"raw/{relative.as_posix()}"
                )
                info = tarfile.TarInfo(archive_name)
                info.mode = stat.S_IMODE(metadata.st_mode)
                info.mtime = int(metadata.st_mtime)
                # Backup portability and privacy do not require local
                # usernames or numeric account ownership.
                info.uid = 0
                info.gid = 0
                info.uname = ""
                info.gname = ""
                if stat.S_ISDIR(metadata.st_mode):
                    info.type = tarfile.DIRTYPE
                    archive.addfile(info)
                    continue
                if stat.S_ISLNK(metadata.st_mode):
                    raise OSError(
                        f"raw archive contains a symbolic link: {path}"
                    )
                if not stat.S_ISREG(metadata.st_mode):
                    raise OSError(
                        f"raw archive contains an unsupported entry: {path}"
                    )

                flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
                if hasattr(os, "O_NOFOLLOW"):
                    flags |= os.O_NOFOLLOW
                descriptor = os.open(path, flags)
                try:
                    opened = os.fstat(descriptor)
                    if (
                        not stat.S_ISREG(opened.st_mode)
                        or (opened.st_dev, opened.st_ino)
                        != (metadata.st_dev, metadata.st_ino)
                    ):
                        raise OSError(
                            f"raw archive entry changed while opening: {path}"
                        )
                    info.type = tarfile.REGTYPE
                    info.size = opened.st_size
                    with os.fdopen(descriptor, "rb", closefd=False) as handle:
                        archive.addfile(info, handle)
                    after = os.fstat(descriptor)
                    before_state = (
                        opened.st_dev,
                        opened.st_ino,
                        opened.st_size,
                        opened.st_mtime_ns,
                    )
                    after_state = (
                        after.st_dev,
                        after.st_ino,
                        after.st_size,
                        after.st_mtime_ns,
                    )
                    if before_state != after_state:
                        raise OSError(
                            f"raw archive entry changed while reading: {path}"
                        )
                finally:
                    os.close(descriptor)
        else:
            info = tarfile.TarInfo("raw")
            info.type = tarfile.DIRTYPE
            info.mode = 0o700
            archive.addfile(info)

    # Fail the backup itself, not a future restore, if tar creation ever
    # records a link/device or a member outside the one raw root.
    with tarfile.open(destination_path, "r:gz") as archive:
        for member in archive.getmembers():
            name = PurePosixPath(member.name)
            if (
                name.is_absolute()
                or ".." in name.parts
                or not name.parts
                or name.parts[0] != "raw"
                or member.issym()
                or member.islnk()
                or member.isdev()
                or (not member.isdir() and not member.isfile())
            ):
                raise OSError(
                    f"generated raw archive contains an unsafe member: {member.name}"
                )
    make_private(destination_path)


def create_paired_backup(
    config: Config,
    backup_dir: Path,
    *,
    timestamp: str | None,
    online_backup: Callable[[Path, Path], None],
    raw_archiver: Callable[[Path, Path], None],
    database_validation: DatabaseValidation,
    schema_version: Callable[[Path], int],
    hash_file: Callable[[Path], str],
    make_private: Callable[[Path], None],
) -> BackupPair:
    """Create and validate one private WAL-safe DB/raw backup pair."""

    if not config.db_path.is_file():
        raise FileNotFoundError(f"database not found: {config.db_path}")
    stamp = timestamp or datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(backup_dir, 0o700)
    db_path = backup_dir / f"tracker-{stamp}.db"
    raw_path = backup_dir / f"raw-{stamp}.tar.gz"
    manifest_path = backup_dir / f"manifest-{stamp}.json"
    collisions = [path for path in (db_path, raw_path, manifest_path) if path.exists()]
    if collisions:
        raise FileExistsError(f"backup destination already exists: {collisions[0]}")

    try:
        online_backup(config.db_path, db_path)
        raw_archiver(config.raw_dir, raw_path)
        validation, counts = database_validation(db_path)
        if validation["integrity_check"] != "ok":
            raise sqlite3.DatabaseError(
                f"backup integrity check failed: {validation['integrity_check']}"
            )
        if validation["foreign_key_violations"]:
            raise sqlite3.IntegrityError("backup contains foreign-key violations")
        manifest = {
            "timestamp": stamp,
            "created_at": datetime.now(UTC).isoformat(),
            "source": {
                "database": str(config.db_path),
                "raw_directory": str(config.raw_dir),
            },
            "db": {"name": db_path.name, "sha256": hash_file(db_path)},
            "raw": {"name": raw_path.name, "sha256": hash_file(raw_path)},
            "schema_version": schema_version(db_path),
            "validation": validation,
            "counts": counts,
        }
        with manifest_path.open("x", encoding="utf-8") as handle:
            json.dump(manifest, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        make_private(manifest_path)
    except BaseException:
        for path in (manifest_path, raw_path, db_path):
            path.unlink(missing_ok=True)
        raise
    return BackupPair(
        directory=backup_dir,
        db_path=db_path,
        raw_path=raw_path,
        manifest_path=manifest_path,
        validation=validation,
        counts=counts,
    )


def copy_member(source: IO[bytes], destination: Path) -> None:
    """Copy one validated tar member to a newly-created file."""

    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as handle:
        shutil.copyfileobj(source, handle)


def restore_raw(
    archive_path: Path,
    destination: Path,
    *,
    member_copier: Callable[[IO[bytes], Path], None] = copy_member,
) -> Path:
    """Safely restore the archive and return its ``raw`` directory."""

    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with tarfile.open(archive_path, "r:gz") as archive:
        for member in archive.getmembers():
            member_path = (destination / member.name).resolve()
            if member_path != root and root not in member_path.parents:
                raise ValueError(f"unsafe raw archive path: {member.name}")
            if member.issym() or member.islnk() or member.isdev():
                raise ValueError(f"unsafe raw archive member: {member.name}")
            if member.isdir():
                member_path.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise ValueError(f"unsupported raw archive member: {member.name}")
            extracted = archive.extractfile(member)
            if extracted is None:
                raise ValueError(f"unreadable raw archive member: {member.name}")
            member_copier(extracted, member_path)
    raw_dir = destination / "raw"
    if not raw_dir.is_dir():
        raise ValueError("raw backup does not contain a raw directory")
    return raw_dir


def candidate_config(
    config: Config,
    *,
    db_path: Path,
    raw_dir: Path,
) -> Config:
    """Retarget config reads and writes to a disposable candidate workspace."""

    return replace(
        config,
        data_dir=db_path.parent,
        db_path=db_path,
        raw_dir=raw_dir,
        log_dir=db_path.parent / "logs",
    )


def rollback_smoke(
    backup: BackupPair,
    directory: Path,
    *,
    raw_restorer: Callable[[Path, Path], Path],
    database_validation: DatabaseValidation,
    hash_file: Callable[[Path], str],
) -> bool:
    """Prove the paired backup can restore its DB and raw components."""

    directory.mkdir(parents=True, exist_ok=True)
    restored_db = directory / "rollback.db"
    shutil.copy2(backup.db_path, restored_db)
    restored_raw = raw_restorer(backup.raw_path, directory / "rollback-raw")
    validation, counts = database_validation(restored_db)
    return (
        restored_raw.is_dir()
        and hash_file(restored_db) == hash_file(backup.db_path)
        and validation["integrity_check"] == "ok"
        and not validation["foreign_key_violations"]
        and counts == backup.counts
    )


def prepare_candidate(
    config: Config,
    backup: BackupPair,
    *,
    candidate_db: Path,
    workspace: Path,
    as_of: date,
    raw_restorer: Callable[[Path, Path], Path],
    config_builder: Callable[..., Config],
    checkpoint: Callable[[Path], None],
    database_validation: DatabaseValidation,
    freshness_check: Callable[[Path, date], dict[str, Any]],
    api_smoke_check: Callable[[Config, date], dict[str, str]],
    make_private: Callable[[Path], None],
    migrate_candidate: Callable[[Path], int],
    required_schema: Callable[[], int],
    rebuild_analysis: Callable[..., RebuildReport],
) -> tuple[RebuildReport, dict[str, Any], dict[str, str], dict[str, int]]:
    """Build and fully validate the candidate used in rehearsal or cutover."""

    shutil.copy2(backup.db_path, candidate_db)
    make_private(candidate_db)
    raw_dir = raw_restorer(backup.raw_path, workspace / "restored")
    candidate = config_builder(config, db_path=candidate_db, raw_dir=raw_dir)
    schema = migrate_candidate(candidate_db)
    required = required_schema()
    if schema != required:
        raise RuntimeError(f"candidate schema did not reach head ({schema} != {required})")
    rebuild = rebuild_analysis(candidate, as_of=as_of, force=True)
    # System health intentionally uses immutable reads, which ignore WAL files.
    # Fold committed frames into the standalone artifact before validation.
    checkpoint(candidate_db)
    validation, counts = database_validation(candidate_db)
    if validation["integrity_check"] != "ok":
        raise sqlite3.DatabaseError("candidate integrity check failed")
    if validation["foreign_key_violations"]:
        raise sqlite3.IntegrityError("candidate contains foreign-key violations")
    for table, source_count in backup.counts.items():
        if table in {"activity_analysis", "daily_analysis", "analysis_invalidations"}:
            continue
        if counts.get(table, 0) < source_count:
            raise RuntimeError(f"candidate lost rows from {table}")
    freshness = freshness_check(candidate_db, as_of)
    if freshness["status"] != "current":
        raise RuntimeError(f"candidate analysis is not current: {freshness['reasons']}")
    api_smoke = api_smoke_check(candidate, as_of)
    if api_smoke != {"health": "ok", "dashboard": "ok"}:
        raise RuntimeError(f"candidate API smoke failed: {api_smoke}")
    return rebuild, freshness, api_smoke, counts


def rehearse(
    config: Config,
    backup: BackupPair,
    *,
    as_of: date,
    prepare: Callable[..., tuple[RebuildReport, dict[str, Any], dict[str, str], dict[str, int]]],
    database_validation: DatabaseValidation,
    rollback_check: Callable[[BackupPair, Path], bool],
    schema_version: Callable[[Path], int],
) -> RehearsalReport:
    """Rebuild a disposable candidate and prove the rollback pair."""

    with tempfile.TemporaryDirectory(prefix="opentrainer-upgrade-") as temp:
        workspace = Path(temp)
        candidate = workspace / "candidate.db"
        rebuild, freshness, api_smoke, counts = prepare(
            config,
            backup,
            candidate_db=candidate,
            workspace=workspace / "candidate-work",
            as_of=as_of,
        )
        validation, _ = database_validation(candidate)
        rollback_ok = rollback_check(backup, workspace / "rollback-work")
        if not rollback_ok:
            raise RuntimeError("rollback smoke failed")
        return RehearsalReport(
            schema_before=schema_version(backup.db_path),
            schema_after=schema_version(candidate),
            integrity_check=str(validation["integrity_check"]),
            foreign_key_violations=list(validation["foreign_key_violations"]),
            source_counts=dict(backup.counts),
            candidate_counts=counts,
            rebuild=rebuild,
            freshness=freshness,
            rollback_smoke=rollback_ok,
            api_smoke=api_smoke,
        )


def rehearse_from_source_copy(
    config: Config,
    *,
    workspace: Path,
    as_of: date,
    timestamp: str | None,
    paths_overlap: Callable[[Path, Path], bool],
    fingerprint_source: Callable[[Config], SourceFingerprint],
    online_backup: Callable[[Path, Path], None],
    hash_file: Callable[[Path], str],
    config_builder: Callable[..., Config],
    upgrade: Callable[..., UpgradeReport],
) -> CopyRehearsalEvidence:
    """Run a rehearsal whose source is itself a disposable WAL-safe copy."""

    protected = {config.db_path, config.db_path.parent, config.raw_dir, config.data_dir}
    for path in protected:
        if paths_overlap(workspace, path):
            raise ValueError(f"rehearsal workspace overlaps configured source data: {path}")

    source_before = fingerprint_source(config)
    workspace.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.chmod(workspace, 0o700)
    copy_path = workspace / "source-copy.db"
    online_backup(config.db_path, copy_path)
    copy_before = hash_file(copy_path)
    copy_config = config_builder(config, db_path=copy_path, raw_dir=config.raw_dir)
    report = upgrade(
        copy_config,
        backup_dir=workspace / "paired-backup",
        dry_run=True,
        rebuild=False,
        as_of=as_of,
        timestamp=timestamp,
    )
    if hash_file(copy_path) != copy_before:
        raise RuntimeError("dry-run unexpectedly changed the disposable source copy")
    source_after = fingerprint_source(config)
    if source_after != source_before:
        raise RuntimeError("configured source data changed during the copy rehearsal")
    return CopyRehearsalEvidence(
        workspace=workspace,
        copy_path=copy_path,
        source_before=source_before,
        source_after=source_after,
        source_unchanged=True,
        upgrade=report,
    )
