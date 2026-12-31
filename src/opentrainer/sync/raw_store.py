"""Persist raw API / FIT payloads under raw_dir and register in raw_files."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from opentrainer.archive.repository import ArchiveCapture, ArchiveRepository
from opentrainer.sources.fit_reader import hash_file


def _api_domain(endpoint: str) -> str:
    if endpoint.startswith("activity-streams-"):
        return "activity_streams"
    if endpoint.startswith("activity-typed-splits-"):
        return "activity_laps"
    if endpoint.startswith("activity-zones-") or endpoint.startswith("hr-zones-"):
        return "activity_zones"
    if endpoint.startswith("lactate-threshold-range-"):
        return "lactate_threshold_range"
    if endpoint.startswith("lactate-threshold-latest-"):
        return "lactate_threshold_latest"
    if endpoint.startswith("personal-records-"):
        return "personal_records"
    if endpoint.startswith("badges-"):
        return "badges"
    if endpoint.startswith("activity-"):
        return "activities"
    for domain in (
        "daily_wellness",
        "sleep",
        "hrv",
        "training_status",
        "intraday_hr",
        "intraday_stress",
        "intraday_spo2",
    ):
        if endpoint.startswith(domain):
            return domain
    return endpoint.split("-", 1)[0].strip() or "api_payload"


def _fit_domain(path: Path) -> str:
    parts = {part.lower() for part in path.parts}
    if "activity" in parts:
        return "fit_activity"
    if "monitor" in parts:
        return "fit_monitor"
    if "sleep" in parts:
        return "fit_sleep"
    return "fit"


@dataclass(frozen=True)
class FitCaptureRegistration:
    """One canonical FIT capture plus whether it was already registered."""

    capture: ArchiveCapture
    duplicate: bool


@dataclass(frozen=True)
class ApiCaptureRegistration:
    """One immutable API capture plus its human-readable compatibility copy."""

    capture: ArchiveCapture
    compatibility_path: Path


def capture_api_json(
    conn: sqlite3.Connection,
    raw_dir: Path,
    *,
    endpoint: str,
    day: date,
    payload: Any,
    domain: str | None = None,
    source_key: str | None = None,
    parser_name: str | None = None,
    parser_version: str = "1",
    coverage_start: str | None = None,
    coverage_end: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> ApiCaptureRegistration:
    """Persist an API payload before any parser or projection sees it.

    The content-addressed blob is the authoritative evidence.  The dated JSON
    copy and ``raw_files`` row remain only for compatibility with older tools.
    Callers that parse the payload must subsequently use
    :meth:`ArchiveRepository.project_capture`, which records ``parsed`` or
    ``failed`` without discarding the original bytes.
    """

    body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    resolved_domain = domain or _api_domain(endpoint)
    day_text = day.isoformat()
    capture_metadata: dict[str, Any] = {"endpoint": endpoint, "day": day_text}
    if metadata:
        capture_metadata.update(metadata)
    capture = ArchiveRepository(conn, raw_dir).capture_bytes(
        body,
        domain=resolved_domain,
        source="garmin_api",
        source_key=source_key or f"{endpoint}:{day_text}",
        parser_name=parser_name or resolved_domain,
        parser_version=parser_version,
        coverage_start=coverage_start or day_text,
        coverage_end=coverage_end or day_text,
        media_type="application/json",
        metadata=capture_metadata,
    )
    dest_dir = raw_dir / "api" / f"{day.year:04d}" / f"{day.month:02d}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{endpoint}-{day_text}.json"
    dest.write_bytes(body)
    dest.chmod(0o600)
    now = datetime.now(UTC).isoformat()
    conn.execute(
        "INSERT INTO raw_files (path, sha256, source, captured_at) "
        "VALUES (?, ?, 'api_export', ?) "
        "ON CONFLICT(path) DO UPDATE SET "
        "sha256=excluded.sha256, captured_at=excluded.captured_at",
        (str(dest), capture.sha256, now),
    )
    return ApiCaptureRegistration(capture=capture, compatibility_path=dest)


def save_api_json(
    conn: sqlite3.Connection,
    raw_dir: Path,
    *,
    endpoint: str,
    day: date,
    payload: Any,
) -> Path:
    """Compatibility wrapper for callers that have not yet adopted projection state."""

    return capture_api_json(
        conn,
        raw_dir,
        endpoint=endpoint,
        day=day,
        payload=payload,
    ).compatibility_path


def capture_api_bytes(
    conn: sqlite3.Connection,
    raw_dir: Path,
    *,
    domain: str,
    source_key: str,
    payload: bytes,
    parser_name: str,
    parser_version: str = "1",
    coverage_start: str | None = None,
    coverage_end: str | None = None,
    media_type: str = "application/octet-stream",
    metadata: dict[str, Any] | None = None,
) -> ArchiveCapture:
    """Capture an opaque Garmin response at its exact byte boundary."""

    capture = ArchiveRepository(conn, raw_dir).capture_bytes(
        payload,
        domain=domain,
        source="garmin_api",
        source_key=source_key,
        parser_name=parser_name,
        parser_version=parser_version,
        coverage_start=coverage_start,
        coverage_end=coverage_end,
        media_type=media_type,
        metadata=metadata,
    )
    conn.execute(
        "INSERT INTO raw_files (path, sha256, source, captured_at) "
        "VALUES (?, ?, 'api_export', ?) "
        "ON CONFLICT(path) DO UPDATE SET "
        "sha256=excluded.sha256, captured_at=excluded.captured_at",
        (str(capture.path), capture.sha256, capture.captured_at),
    )
    return capture


def register_fit_capture(
    conn: sqlite3.Connection,
    raw_dir: Path,
    src: Path,
) -> FitCaptureRegistration:
    """Capture a FIT once by domain/SHA while retaining its projection state.

    Returning the existing capture is intentional: callers must be able to
    repair a missing DB projection instead of treating a duplicate blob as
    proof that parsing previously succeeded.
    """

    sha = hash_file(src)
    domain = _fit_domain(src)
    repository = ArchiveRepository(conn, raw_dir)
    existing = conn.execute(
        """
        SELECT c.id
        FROM archive_captures c
        WHERE c.domain = ?
          AND c.source = 'fit_usb'
          AND c.blob_sha256 = ?
        ORDER BY c.id
        LIMIT 1
        """,
        (domain, sha),
    ).fetchone()
    if existing is not None:
        capture = repository.get_capture(int(existing[0]))
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at) "
            "VALUES (?, ?, 'fit_usb', ?) "
            "ON CONFLICT(path) DO UPDATE SET "
            "sha256=excluded.sha256, captured_at=excluded.captured_at",
            (str(capture.path), capture.sha256, capture.captured_at),
        )
        return FitCaptureRegistration(capture=capture, duplicate=True)

    mtime = datetime.fromtimestamp(src.stat().st_mtime, tz=UTC)
    capture = repository.capture_file(
        src,
        domain=domain,
        source="fit_usb",
        source_key=sha,
        captured_at=mtime.isoformat(),
        parser_name=domain,
        parser_version="1",
        coverage_provenance="imported_file",
        media_type="application/vnd.ant.fit",
        metadata={"original_filename": src.name},
        prefer_hardlink=False,
    )
    dest = capture.path
    conn.execute(
        "INSERT INTO raw_files (path, sha256, source, captured_at) "
        "VALUES (?, ?, 'fit_usb', ?) "
        "ON CONFLICT(path) DO UPDATE SET "
        "sha256=excluded.sha256, captured_at=excluded.captured_at",
        (str(dest), capture.sha256, mtime.isoformat()),
    )
    return FitCaptureRegistration(capture=capture, duplicate=False)


def register_fit_file(
    conn: sqlite3.Connection,
    raw_dir: Path,
    src: Path,
) -> Path | None:
    """Compatibility wrapper returning ``None`` for an existing FIT blob."""

    registration = register_fit_capture(conn, raw_dir, src)
    return None if registration.duplicate else registration.capture.path
