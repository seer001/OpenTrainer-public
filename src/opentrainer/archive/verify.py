"""Integrity and coverage verification for Archive v2."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from opentrainer.archive.repository import (
    UnsafeArchivePath,
    canonical_relative_path,
    safe_archive_path,
    sha256_file,
)
from opentrainer.db.migrate import require_current_schema


@dataclass(frozen=True)
class VerificationIssue:
    severity: str
    code: str
    message: str
    sha256: str | None = None
    capture_id: int | None = None
    domain: str | None = None


@dataclass(frozen=True)
class ArchiveVerification:
    valid: bool
    blob_count: int
    capture_count: int
    verified_bytes: int
    coverage: dict[str, dict[str, int]]
    provenance: dict[str, dict[str, int]]
    issues: tuple[VerificationIssue, ...]

    @property
    def error_count(self) -> int:
        return sum(issue.severity == "error" for issue in self.issues)

    @property
    def warning_count(self) -> int:
        return sum(issue.severity == "warning" for issue in self.issues)


def _issue(
    issues: list[VerificationIssue],
    severity: str,
    code: str,
    message: str,
    *,
    sha256: str | None = None,
    capture_id: int | None = None,
    domain: str | None = None,
) -> None:
    issues.append(
        VerificationIssue(
            severity=severity,
            code=code,
            message=message,
            sha256=sha256,
            capture_id=capture_id,
            domain=domain,
        )
    )


def verify_archive(
    db_path: Path,
    raw_root: Path,
    *,
    domain: str | None = None,
) -> ArchiveVerification:
    """Verify content hashes, path containment, parse status, and coverage."""

    require_current_schema(db_path)
    issues: list[VerificationIssue] = []
    coverage_counts: defaultdict[str, Counter[str]] = defaultdict(Counter)
    provenance_counts: defaultdict[str, Counter[str]] = defaultdict(Counter)
    checked_blobs: set[str] = set()
    verified_bytes = 0

    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        capture_sql = """
            SELECT c.id, c.blob_sha256, c.domain, c.parse_status,
                   c.parser_name, c.parser_version, c.parse_error,
                   c.coverage_provenance, c.coverage_start, c.coverage_end,
                   c.metadata_json
            FROM archive_captures c
        """
        params: tuple[str, ...] = ()
        if domain is not None:
            capture_sql += " WHERE c.domain = ?"
            params = (domain,)
        capture_sql += " ORDER BY c.id"
        captures = conn.execute(capture_sql, params).fetchall()
        for row in captures:
            (
                capture_id,
                digest,
                capture_domain,
                status,
                parser_name,
                parser_version,
                parse_error,
                provenance,
                coverage_start,
                coverage_end,
                metadata_json,
            ) = row
            capture_domain = str(capture_domain)
            coverage_counts[capture_domain][str(status)] += 1
            provenance_counts[capture_domain][str(provenance)] += 1
            checked_blobs.add(str(digest))
            if status == "failed":
                _issue(
                    issues,
                    "warning",
                    "parse_failed",
                    str(parse_error or "capture parsing failed"),
                    sha256=str(digest),
                    capture_id=int(capture_id),
                    domain=capture_domain,
                )
            elif status == "repair_needed":
                _issue(
                    issues,
                    "error",
                    "projection_repair_needed",
                    "capture projection is missing or incomplete",
                    sha256=str(digest),
                    capture_id=int(capture_id),
                    domain=capture_domain,
                )
            elif status == "stored":
                _issue(
                    issues,
                    "warning",
                    "not_yet_parsed",
                    "capture is stored but has not been projected",
                    sha256=str(digest),
                    capture_id=int(capture_id),
                    domain=capture_domain,
                )
            if status == "parsed" and (not parser_name or not parser_version):
                _issue(
                    issues,
                    "warning",
                    "parser_provenance_missing",
                    "parsed capture does not identify both parser name and version",
                    sha256=str(digest),
                    capture_id=int(capture_id),
                    domain=capture_domain,
                )
            if (
                coverage_start is not None
                and coverage_end is not None
                and str(coverage_start) > str(coverage_end)
            ):
                _issue(
                    issues,
                    "error",
                    "invalid_coverage_range",
                    "coverage start is after coverage end",
                    capture_id=int(capture_id),
                    domain=capture_domain,
                )
            if metadata_json is not None:
                try:
                    decoded = json.loads(str(metadata_json))
                    if not isinstance(decoded, dict):
                        raise ValueError("metadata must be a JSON object")
                except (json.JSONDecodeError, ValueError) as exc:
                    _issue(
                        issues,
                        "error",
                        "invalid_metadata",
                        str(exc),
                        capture_id=int(capture_id),
                        domain=capture_domain,
                    )

        if domain is None:
            blob_rows = conn.execute(
                "SELECT sha256, relative_path, byte_size FROM archive_blobs ORDER BY sha256"
            ).fetchall()
        elif checked_blobs:
            marks = ",".join("?" for _ in checked_blobs)
            blob_rows = conn.execute(
                "SELECT sha256, relative_path, byte_size FROM archive_blobs "
                f"WHERE sha256 IN ({marks}) ORDER BY sha256",
                tuple(sorted(checked_blobs)),
            ).fetchall()
        else:
            blob_rows = []

        registered_paths: set[str] = set()
        for digest, relative_path, byte_size in blob_rows:
            digest = str(digest)
            relative_path = str(relative_path)
            registered_paths.add(relative_path)
            if relative_path != canonical_relative_path(digest):
                _issue(
                    issues,
                    "error",
                    "noncanonical_blob_path",
                    f"expected {canonical_relative_path(digest)}, got {relative_path}",
                    sha256=digest,
                )
            try:
                path = safe_archive_path(raw_root, relative_path)
            except UnsafeArchivePath as exc:
                _issue(
                    issues,
                    "error",
                    "unsafe_blob_path",
                    str(exc),
                    sha256=digest,
                )
                continue
            if path.is_symlink() or not path.is_file():
                _issue(
                    issues,
                    "error",
                    "blob_missing",
                    "content-addressed blob is missing or is not a regular file",
                    sha256=digest,
                )
                continue
            actual_size = path.stat().st_size
            if actual_size != int(byte_size):
                _issue(
                    issues,
                    "error",
                    "blob_size_mismatch",
                    f"expected {byte_size} bytes, got {actual_size}",
                    sha256=digest,
                )
                continue
            actual_digest = sha256_file(path)
            if actual_digest != digest:
                _issue(
                    issues,
                    "error",
                    "blob_hash_mismatch",
                    f"content hashes to {actual_digest}",
                    sha256=digest,
                )
                continue
            verified_bytes += actual_size

        foreign_keys = conn.execute("PRAGMA foreign_key_check").fetchall()
        for table, rowid, parent, _fkid in foreign_keys:
            _issue(
                issues,
                "error",
                "foreign_key_violation",
                f"{table} row {rowid} references missing {parent}",
            )

        if domain is None:
            for stored_path, in conn.execute("SELECT path FROM raw_files"):
                raw_path = Path(str(stored_path))
                try:
                    if raw_path.is_absolute():
                        _issue(
                            issues,
                            "warning",
                            "legacy_absolute_raw_path",
                            "raw_files still contains an absolute compatibility path",
                        )
                        path = raw_path
                    else:
                        path = safe_archive_path(raw_root, str(stored_path))
                except UnsafeArchivePath as exc:
                    _issue(issues, "error", "unsafe_raw_file_path", str(exc))
                    continue
                if not path.is_file():
                    _issue(
                        issues,
                        "error",
                        "raw_file_missing",
                        f"compatibility raw file is missing: {stored_path}",
                    )

            archive_dir = raw_root / "sha256"
            if archive_dir.is_dir():
                for path in archive_dir.rglob("*"):
                    if not path.is_file():
                        continue
                    try:
                        relative = path.relative_to(raw_root).as_posix()
                    except ValueError:
                        continue
                    if relative not in registered_paths:
                        _issue(
                            issues,
                            "warning",
                            "orphan_blob_file",
                            f"unreferenced content-addressed file: {relative}",
                        )

    frozen_coverage = {
        key: dict(sorted(value.items())) for key, value in sorted(coverage_counts.items())
    }
    frozen_provenance = {
        key: dict(sorted(value.items())) for key, value in sorted(provenance_counts.items())
    }
    return ArchiveVerification(
        valid=not any(issue.severity == "error" for issue in issues),
        blob_count=len(blob_rows),
        capture_count=len(captures),
        verified_bytes=verified_bytes,
        coverage=frozen_coverage,
        provenance=frozen_provenance,
        issues=tuple(issues),
    )
