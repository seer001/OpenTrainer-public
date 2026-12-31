"""Content-addressed blob storage and capture-first projection helpers."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

_BUFFER_SIZE = 1024 * 1024
_MAX_PARSE_ERROR = 2_000
_PROJECTION_SAVEPOINT = "archive_projection"


class UnsafeArchivePath(ValueError):
    """Raised when an archive path could escape the configured raw root."""


class ArchiveBlobMismatch(RuntimeError):
    """Raised when bytes on disk do not match their content address."""


@dataclass(frozen=True)
class ArchiveCapture:
    id: int
    sha256: str
    relative_path: str
    path: Path
    byte_size: int
    domain: str
    source: str
    source_key: str
    captured_at: str
    parse_status: str
    parser_name: str | None
    parser_version: str | None
    coverage_provenance: str


@dataclass(frozen=True)
class ProjectionOutcome[T]:
    """Result of a capture-first projection attempt.

    A failed outcome is returned instead of raised by default.  This allows the
    caller's surrounding transaction to commit the durable failed capture while
    every projection write is rolled back to a savepoint.
    """

    capture: ArchiveCapture
    status: str
    value: T | None = None
    error: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.status in {"parsed", "repaired", "already_projected"}


def canonical_relative_path(sha256: str) -> str:
    """Return the one canonical, filename-independent path for a SHA-256 blob."""

    _validate_digest(sha256)
    return f"sha256/{sha256[:2]}/{sha256[2:4]}/{sha256}"


def safe_archive_path(raw_root: Path, relative_path: str) -> Path:
    """Resolve a stored POSIX path and prove that it remains under ``raw_root``."""

    pure = PurePosixPath(relative_path)
    if (
        not relative_path
        or pure.is_absolute()
        or "\\" in relative_path
        or any(part in {"", ".", ".."} for part in pure.parts)
    ):
        raise UnsafeArchivePath(f"unsafe archive relative path: {relative_path!r}")
    root = raw_root.resolve()
    candidate = root.joinpath(*pure.parts)
    # resolve(strict=False) catches a pre-existing symlink in any parent.
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise UnsafeArchivePath(
            f"archive path escapes configured raw root: {relative_path!r}"
        ) from exc
    return candidate


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_BUFFER_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_digest(digest: str) -> None:
    if (
        len(digest) != 64
        or digest != digest.lower()
        or any(char not in "0123456789abcdef" for char in digest)
    ):
        raise ValueError(f"invalid SHA-256 digest: {digest!r}")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _json_text(value: Mapping[str, Any] | None) -> str | None:
    if value is None:
        return None
    return json.dumps(
        dict(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _validate_label(value: str, field: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field} must not be empty")
    return cleaned


class ArchiveRepository:
    """Repository backed by ``archive_blobs`` and ``archive_captures``.

    The supplied SQLite connection remains transaction-owned by the caller.
    Blob files are immutable and may outlive a rolled-back database transaction;
    such unreferenced files are harmless and are reported by archive verification.
    """

    def __init__(self, conn: sqlite3.Connection, raw_root: Path) -> None:
        self.conn = conn
        self.raw_root = raw_root
        self.raw_root.mkdir(parents=True, exist_ok=True)
        self.raw_root.chmod(0o700)

    def capture_bytes(
        self,
        body: bytes,
        *,
        domain: str,
        source: str,
        source_key: str,
        captured_at: str | None = None,
        parser_name: str | None = None,
        parser_version: str | None = None,
        coverage_provenance: str = "original_payload",
        coverage_start: str | None = None,
        coverage_end: str | None = None,
        media_type: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> ArchiveCapture:
        digest = hashlib.sha256(body).hexdigest()
        relative = canonical_relative_path(digest)
        destination = safe_archive_path(self.raw_root, relative)
        self._store_bytes(body, destination, digest)
        return self._register_capture(
            digest=digest,
            relative_path=relative,
            byte_size=len(body),
            domain=domain,
            source=source,
            source_key=source_key,
            captured_at=captured_at,
            parser_name=parser_name,
            parser_version=parser_version,
            coverage_provenance=coverage_provenance,
            coverage_start=coverage_start,
            coverage_end=coverage_end,
            media_type=media_type,
            metadata=metadata,
        )

    def capture_json(
        self,
        payload: Any,
        **kwargs: Any,
    ) -> ArchiveCapture:
        """Serialize canonical UTF-8 JSON, store it, then register the capture."""

        body = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        kwargs.setdefault("media_type", "application/json")
        return self.capture_bytes(body, **kwargs)

    def capture_file(
        self,
        source_path: Path,
        *,
        domain: str,
        source: str,
        source_key: str,
        captured_at: str | None = None,
        parser_name: str | None = None,
        parser_version: str | None = None,
        coverage_provenance: str = "imported_file",
        coverage_start: str | None = None,
        coverage_end: str | None = None,
        media_type: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        prefer_hardlink: bool = False,
    ) -> ArchiveCapture:
        if not source_path.is_file():
            raise FileNotFoundError(source_path)
        digest = sha256_file(source_path)
        relative = canonical_relative_path(digest)
        destination = safe_archive_path(self.raw_root, relative)
        self._store_file(
            source_path,
            destination,
            digest,
            prefer_hardlink=prefer_hardlink,
        )
        return self._register_capture(
            digest=digest,
            relative_path=relative,
            byte_size=source_path.stat().st_size,
            domain=domain,
            source=source,
            source_key=source_key,
            captured_at=captured_at,
            parser_name=parser_name,
            parser_version=parser_version,
            coverage_provenance=coverage_provenance,
            coverage_start=coverage_start,
            coverage_end=coverage_end,
            media_type=media_type,
            metadata=metadata,
        )

    def get_capture(self, capture_id: int) -> ArchiveCapture:
        row = self.conn.execute(
            """
            SELECT c.id, c.blob_sha256, b.relative_path, b.byte_size,
                   c.domain, c.source, c.source_key, c.captured_at,
                   c.parse_status, c.parser_name, c.parser_version,
                   c.coverage_provenance
            FROM archive_captures c
            JOIN archive_blobs b ON b.sha256 = c.blob_sha256
            WHERE c.id = ?
            """,
            (capture_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"archive capture not found: {capture_id}")
        return self._capture_from_row(row)

    def mark_parsed(self, capture_id: int) -> ArchiveCapture:
        cursor = self.conn.execute(
            """
            UPDATE archive_captures
            SET parse_status = 'parsed', parsed_at = ?,
                parse_error_code = NULL, parse_error = NULL
            WHERE id = ?
            """,
            (_utc_now(), capture_id),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"archive capture not found: {capture_id}")
        return self.get_capture(capture_id)

    def mark_repair_needed(
        self,
        capture_id: int,
        *,
        reason: str = "projection_missing",
    ) -> ArchiveCapture:
        cursor = self.conn.execute(
            """
            UPDATE archive_captures
            SET parse_status = 'repair_needed', parsed_at = NULL,
                parse_error_code = ?, parse_error = NULL
            WHERE id = ?
            """,
            (reason[:100], capture_id),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"archive capture not found: {capture_id}")
        return self.get_capture(capture_id)

    def mark_failed(
        self,
        capture_id: int,
        error: BaseException | str,
        *,
        error_code: str = "parse_failed",
    ) -> ArchiveCapture:
        message = str(error).strip()
        if not message:
            message = type(error).__name__ if isinstance(error, BaseException) else "parse failed"
        cursor = self.conn.execute(
            """
            UPDATE archive_captures
            SET parse_status = 'failed', parsed_at = NULL,
                parse_error_code = ?, parse_error = ?
            WHERE id = ?
            """,
            (error_code[:100], message[:_MAX_PARSE_ERROR], capture_id),
        )
        if cursor.rowcount != 1:
            raise KeyError(f"archive capture not found: {capture_id}")
        return self.get_capture(capture_id)

    def project_capture[T](
        self,
        capture: ArchiveCapture | int,
        projector: Callable[[ArchiveCapture], T],
        *,
        projection_present: Callable[[ArchiveCapture], bool] | None = None,
        raise_on_error: bool = False,
    ) -> ProjectionOutcome[T]:
        """Project one already-durable capture inside a rollback savepoint.

        ``projection_present`` closes the duplicate-raw hole: a capture marked
        parsed is skipped only when its expected projection still exists.
        Otherwise it is marked ``repair_needed`` and projected again.
        """

        current = self.get_capture(capture if isinstance(capture, int) else capture.id)
        if current.parse_status == "parsed" and (
            projection_present is None or projection_present(current)
        ):
            return ProjectionOutcome(current, "already_projected")
        repairing = current.parse_status == "parsed"
        if repairing:
            current = self.mark_repair_needed(current.id)

        self.conn.execute(f"SAVEPOINT {_PROJECTION_SAVEPOINT}")
        try:
            value = projector(current)
        except BaseException as exc:
            self.conn.execute(f"ROLLBACK TO {_PROJECTION_SAVEPOINT}")
            self.conn.execute(f"RELEASE {_PROJECTION_SAVEPOINT}")
            failed = self.mark_failed(current.id, exc)
            if raise_on_error:
                raise
            return ProjectionOutcome(failed, "failed", error=str(exc)[:_MAX_PARSE_ERROR])
        self.conn.execute(f"RELEASE {_PROJECTION_SAVEPOINT}")
        parsed = self.mark_parsed(current.id)
        return ProjectionOutcome(parsed, "repaired" if repairing else "parsed", value=value)

    def capture_then_project_bytes[T](
        self,
        body: bytes,
        projector: Callable[[ArchiveCapture], T],
        *,
        projection_present: Callable[[ArchiveCapture], bool] | None = None,
        raise_on_error: bool = False,
        **capture_kwargs: Any,
    ) -> ProjectionOutcome[T]:
        capture = self.capture_bytes(body, **capture_kwargs)
        return self.project_capture(
            capture,
            projector,
            projection_present=projection_present,
            raise_on_error=raise_on_error,
        )

    def capture_then_project_json[T](
        self,
        payload: Any,
        projector: Callable[[ArchiveCapture], T],
        *,
        projection_present: Callable[[ArchiveCapture], bool] | None = None,
        raise_on_error: bool = False,
        **capture_kwargs: Any,
    ) -> ProjectionOutcome[T]:
        body = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        capture_kwargs.setdefault("media_type", "application/json")
        return self.capture_then_project_bytes(
            body,
            projector,
            projection_present=projection_present,
            raise_on_error=raise_on_error,
            **capture_kwargs,
        )

    def capture_then_project_file[T](
        self,
        source_path: Path,
        projector: Callable[[ArchiveCapture], T],
        *,
        projection_present: Callable[[ArchiveCapture], bool] | None = None,
        raise_on_error: bool = False,
        **capture_kwargs: Any,
    ) -> ProjectionOutcome[T]:
        capture = self.capture_file(source_path, **capture_kwargs)
        return self.project_capture(
            capture,
            projector,
            projection_present=projection_present,
            raise_on_error=raise_on_error,
        )

    def _register_capture(
        self,
        *,
        digest: str,
        relative_path: str,
        byte_size: int,
        domain: str,
        source: str,
        source_key: str,
        captured_at: str | None,
        parser_name: str | None,
        parser_version: str | None,
        coverage_provenance: str,
        coverage_start: str | None,
        coverage_end: str | None,
        media_type: str | None,
        metadata: Mapping[str, Any] | None,
    ) -> ArchiveCapture:
        captured = captured_at or _utc_now()
        domain = _validate_label(domain, "domain")
        source = _validate_label(source, "source")
        source_key = _validate_label(source_key, "source_key")
        self.conn.execute(
            """
            INSERT INTO archive_blobs (
                sha256, relative_path, byte_size, stored_at, media_type
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(sha256) DO NOTHING
            """,
            (digest, relative_path, byte_size, _utc_now(), media_type),
        )
        blob = self.conn.execute(
            "SELECT relative_path, byte_size FROM archive_blobs WHERE sha256 = ?",
            (digest,),
        ).fetchone()
        if blob is None or str(blob[0]) != relative_path or int(blob[1]) != byte_size:
            raise ArchiveBlobMismatch(f"archive blob metadata mismatch for {digest}")
        self.conn.execute(
            """
            INSERT INTO archive_captures (
                blob_sha256, domain, source, source_key, captured_at,
                parser_name, parser_version, parse_status,
                coverage_provenance, coverage_start, coverage_end,
                metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'stored', ?, ?, ?, ?)
            ON CONFLICT(
                domain, source, source_key, captured_at, blob_sha256
            ) DO NOTHING
            """,
            (
                digest,
                domain,
                source,
                source_key,
                captured,
                parser_name,
                parser_version,
                coverage_provenance,
                coverage_start,
                coverage_end,
                _json_text(metadata),
            ),
        )
        row = self.conn.execute(
            """
            SELECT c.id, c.blob_sha256, b.relative_path, b.byte_size,
                   c.domain, c.source, c.source_key, c.captured_at,
                   c.parse_status, c.parser_name, c.parser_version,
                   c.coverage_provenance
            FROM archive_captures c
            JOIN archive_blobs b ON b.sha256 = c.blob_sha256
            WHERE c.domain = ? AND c.source = ? AND c.source_key = ?
              AND c.captured_at = ? AND c.blob_sha256 = ?
            """,
            (domain, source, source_key, captured, digest),
        ).fetchone()
        assert row is not None
        return self._capture_from_row(row)

    def _capture_from_row(self, row: sqlite3.Row | tuple[Any, ...]) -> ArchiveCapture:
        relative = str(row[2])
        return ArchiveCapture(
            id=int(row[0]),
            sha256=str(row[1]),
            relative_path=relative,
            path=safe_archive_path(self.raw_root, relative),
            byte_size=int(row[3]),
            domain=str(row[4]),
            source=str(row[5]),
            source_key=str(row[6]),
            captured_at=str(row[7]),
            parse_status=str(row[8]),
            parser_name=None if row[9] is None else str(row[9]),
            parser_version=None if row[10] is None else str(row[10]),
            coverage_provenance=str(row[11]),
        )

    def _store_bytes(self, body: bytes, destination: Path, digest: str) -> None:
        if destination.exists():
            self._verify_existing(destination, digest, len(body))
            return
        destination.parent.mkdir(parents=True, exist_ok=True)
        self._assert_directory_safe(destination.parent)
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{digest}.",
            suffix=".tmp",
            dir=destination.parent,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
            temporary.chmod(0o600)
            os.replace(temporary, destination)
            destination.chmod(0o600)
        finally:
            temporary.unlink(missing_ok=True)
        self._verify_existing(destination, digest, len(body))

    def _store_file(
        self,
        source: Path,
        destination: Path,
        digest: str,
        *,
        prefer_hardlink: bool,
    ) -> None:
        size = source.stat().st_size
        if destination.exists():
            self._verify_existing(destination, digest, size)
            return
        destination.parent.mkdir(parents=True, exist_ok=True)
        self._assert_directory_safe(destination.parent)
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{digest}.",
            suffix=".tmp",
            dir=destination.parent,
        )
        os.close(fd)
        temporary = Path(temporary_name)
        temporary.unlink()
        try:
            source_mode = source.stat().st_mode & 0o777
            hardlink_safe = prefer_hardlink and source_mode == 0o600
            if hardlink_safe:
                try:
                    os.link(source, temporary)
                except OSError:
                    shutil.copy2(source, temporary)
            else:
                shutil.copy2(source, temporary)
            temporary.chmod(0o600)
            os.replace(temporary, destination)
            destination.chmod(0o600)
        finally:
            temporary.unlink(missing_ok=True)
        self._verify_existing(destination, digest, size)

    def _assert_directory_safe(self, directory: Path) -> None:
        root = self.raw_root.resolve()
        resolved = directory.resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise UnsafeArchivePath(f"archive directory escapes raw root: {directory}") from exc

    @staticmethod
    def _verify_existing(path: Path, digest: str, byte_size: int) -> None:
        if path.is_symlink() or not path.is_file():
            raise ArchiveBlobMismatch(f"archive blob is not a regular file: {path}")
        if path.stat().st_size != byte_size or sha256_file(path) != digest:
            raise ArchiveBlobMismatch(f"archive blob content mismatch: {path}")
