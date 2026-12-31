"""Plan and apply migration of legacy ``raw_files`` into Archive v2."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from opentrainer.archive.repository import (
    ArchiveRepository,
    canonical_relative_path,
    safe_archive_path,
    sha256_file,
)
from opentrainer.db.migrate import require_current_schema


class ArchiveReindexBlocked(RuntimeError):
    """Raised when an apply would read an unsafe or missing legacy path."""

    def __init__(self, errors: tuple[str, ...]) -> None:
        self.errors = errors
        super().__init__("archive reindex blocked: " + "; ".join(errors))


@dataclass(frozen=True)
class ReindexItem:
    legacy_path: str
    source_path: Path
    source: str
    captured_at: str
    parsed_at: str | None
    recorded_sha256: str
    actual_sha256: str | None
    canonical_path: str | None
    byte_size: int | None
    action: str
    warning: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class ReindexReport:
    dry_run: bool
    items: tuple[ReindexItem, ...]
    applied_count: int
    reused_count: int
    hardlink_or_copy_count: int
    warnings: tuple[str, ...]
    errors: tuple[str, ...]

    @property
    def safe_to_apply(self) -> bool:
        return not self.errors


def _validated_legacy_roots(legacy_roots: Sequence[Path]) -> tuple[Path, ...]:
    validated: list[Path] = []
    for supplied_root in legacy_roots:
        if not supplied_root.is_absolute():
            raise ValueError(
                f"trusted legacy root must be absolute: {supplied_root}"
            )
        if supplied_root.is_symlink():
            raise ValueError(
                f"trusted legacy root must not be a symlink: {supplied_root}"
            )
        try:
            resolved = supplied_root.resolve(strict=True)
        except FileNotFoundError as exc:
            raise ValueError(
                f"trusted legacy root does not exist: {supplied_root}"
            ) from exc
        if not resolved.is_dir():
            raise ValueError(
                f"trusted legacy root is not a directory: {supplied_root}"
            )
        if resolved not in validated:
            validated.append(resolved)
    return tuple(validated)


def _source_path(
    raw_root: Path,
    stored_path: str,
    *,
    legacy_roots: tuple[Path, ...],
) -> Path:
    candidate = Path(stored_path)
    if not candidate.is_absolute():
        candidate = safe_archive_path(raw_root, stored_path)
    resolved = candidate.resolve(strict=True)
    allowed_roots = (raw_root.resolve(strict=True), *legacy_roots)
    if not any(resolved.is_relative_to(root) for root in allowed_roots):
        raise ValueError(
            "legacy absolute raw path is outside the configured raw root "
            "and trusted legacy roots"
        )
    if candidate.is_symlink() or not resolved.is_file():
        raise ValueError("legacy raw path is not a regular non-symlink file")
    return resolved


def _domain_for(path: Path, source: str) -> tuple[str, str | None]:
    name = path.name.lower()
    if source == "fit_usb" or name.endswith(".fit"):
        joined = "/".join(part.lower() for part in path.parts)
        if "activity" in joined:
            return "fit_activity", "fit_activity"
        if "monitor" in joined:
            return "fit_monitor", "fit_monitor"
        if "sleep" in joined:
            return "fit_sleep", "fit_sleep"
        return "fit", None
    if name.startswith("daily_wellness"):
        return "daily_wellness", "daily_wellness"
    if name.startswith("hrv"):
        return "hrv", "hrv"
    if name.startswith("training_status"):
        return "training_status", "training_status"
    if name.startswith("intraday_hr"):
        return "intraday_hr", "intraday_hr"
    if name.startswith("intraday_stress"):
        return "intraday_stress", "intraday_stress"
    if name.startswith("intraday_spo2"):
        return "intraday_spo2", "intraday_spo2"
    if name.startswith("hr-zones-"):
        return "activity_zones", "activity_zones"
    if name.startswith("activity-"):
        return "activities", "activity"
    return "legacy_raw", None


def _build_plan(
    conn: sqlite3.Connection,
    raw_root: Path,
    *,
    legacy_roots: tuple[Path, ...],
) -> tuple[ReindexItem, ...]:
    rows = conn.execute(
        "SELECT path, sha256, source, captured_at, parsed_at "
        "FROM raw_files ORDER BY path"
    ).fetchall()
    items: list[ReindexItem] = []
    for stored_path, recorded_sha, source, captured_at, parsed_at in rows:
        legacy = str(stored_path)
        fallback_path = Path(legacy) if Path(legacy).is_absolute() else raw_root / legacy
        try:
            source_path = _source_path(
                raw_root,
                legacy,
                legacy_roots=legacy_roots,
            )
            actual = sha256_file(source_path)
            canonical = canonical_relative_path(actual)
            destination = safe_archive_path(raw_root, canonical)
            warning = None
            if str(recorded_sha) != actual:
                warning = "recorded SHA-256 differs from bytes on disk; actual digest will win"
            registered = conn.execute(
                "SELECT 1 FROM archive_blobs b "
                "JOIN archive_captures c ON c.blob_sha256 = b.sha256 "
                "WHERE b.sha256 = ? AND b.relative_path = ?",
                (actual, canonical),
            ).fetchone()
            if legacy == canonical and registered is not None:
                action = "indexed"
            else:
                action = "reuse" if destination.exists() else "materialize"
            item = ReindexItem(
                legacy_path=legacy,
                source_path=source_path,
                source=str(source),
                captured_at=str(captured_at),
                parsed_at=None if parsed_at is None else str(parsed_at),
                recorded_sha256=str(recorded_sha),
                actual_sha256=actual,
                canonical_path=canonical,
                byte_size=source_path.stat().st_size,
                action=action,
                warning=warning,
            )
        except (FileNotFoundError, OSError, ValueError) as exc:
            item = ReindexItem(
                legacy_path=legacy,
                source_path=fallback_path,
                source=str(source),
                captured_at=str(captured_at),
                parsed_at=None if parsed_at is None else str(parsed_at),
                recorded_sha256=str(recorded_sha),
                actual_sha256=None,
                canonical_path=None,
                byte_size=None,
                action="blocked",
                error=str(exc),
            )
        items.append(item)
    return tuple(items)


def reindex_raw_files(
    db_path: Path,
    raw_root: Path,
    *,
    apply: bool = False,
    prefer_hardlink: bool = True,
    legacy_roots: Sequence[Path] = (),
) -> ReindexReport:
    """Plan or apply the legacy raw-file migration without deleting old files."""

    require_current_schema(db_path)
    raw_root.mkdir(parents=True, exist_ok=True)
    validated_legacy_roots = _validated_legacy_roots(legacy_roots)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        items = _build_plan(
            conn,
            raw_root,
            legacy_roots=validated_legacy_roots,
        )
        warnings = tuple(
            f"{item.legacy_path}: {item.warning}" for item in items if item.warning
        )
        errors = tuple(f"{item.legacy_path}: {item.error}" for item in items if item.error)
        if not apply:
            return ReindexReport(
                dry_run=True,
                items=items,
                applied_count=0,
                reused_count=sum(item.action in {"reuse", "indexed"} for item in items),
                hardlink_or_copy_count=sum(item.action == "materialize" for item in items),
                warnings=warnings,
                errors=errors,
            )
        if errors:
            raise ArchiveReindexBlocked(errors)

        repository = ArchiveRepository(conn, raw_root)
        for item in items:
            if item.action == "indexed":
                continue
            assert item.actual_sha256 is not None
            assert item.canonical_path is not None
            domain, parser_name = _domain_for(item.source_path, item.source)
            capture = repository.capture_file(
                item.source_path,
                domain=domain,
                source=item.source,
                source_key=item.legacy_path,
                captured_at=item.captured_at,
                parser_name=parser_name,
                parser_version="legacy",
                coverage_provenance=(
                    "imported_file" if item.source == "fit_usb" else "original_payload"
                ),
                metadata={
                    "legacy_path": item.legacy_path,
                    "legacy_recorded_sha256": item.recorded_sha256,
                },
                prefer_hardlink=prefer_hardlink,
            )
            if item.parsed_at is not None:
                repository.mark_parsed(capture.id)

            # raw_files is only a compatibility ledger.  It cannot represent
            # multiple captures of one blob, so collisions collapse here while
            # archive_captures retains every source key and timestamp.
            conn.execute("DELETE FROM raw_files WHERE path = ?", (item.legacy_path,))
            conn.execute(
                """
                INSERT INTO raw_files (
                    path, sha256, source, captured_at, parsed_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    sha256 = excluded.sha256,
                    source = excluded.source,
                    captured_at = excluded.captured_at,
                    parsed_at = COALESCE(excluded.parsed_at, raw_files.parsed_at)
                """,
                (
                    item.canonical_path,
                    item.actual_sha256,
                    item.source,
                    item.captured_at,
                    item.parsed_at,
                ),
            )
        conn.commit()
        return ReindexReport(
            dry_run=False,
            items=items,
            applied_count=sum(item.action != "indexed" for item in items),
            reused_count=sum(item.action in {"reuse", "indexed"} for item in items),
            hardlink_or_copy_count=sum(item.action == "materialize" for item in items),
            warnings=warnings,
            errors=(),
        )
