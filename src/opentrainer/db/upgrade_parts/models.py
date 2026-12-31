"""Immutable value objects shared by database upgrade domains."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opentrainer.analysis.rebuild import RebuildReport


@dataclass(frozen=True)
class BackupPair:
    """Paths and validation metadata for one database/raw backup pair."""

    directory: Path
    db_path: Path
    raw_path: Path
    manifest_path: Path
    validation: dict[str, Any]
    counts: dict[str, int]


@dataclass(frozen=True)
class RehearsalReport:
    """Evidence collected from a disposable migration/rebuild rehearsal."""

    schema_before: int
    schema_after: int
    integrity_check: str
    foreign_key_violations: list[list[Any]]
    source_counts: dict[str, int]
    candidate_counts: dict[str, int]
    rebuild: RebuildReport
    freshness: dict[str, Any]
    rollback_smoke: bool
    api_smoke: dict[str, str]


@dataclass(frozen=True)
class UpgradeReport:
    """Complete operator-facing result for a dry-run or approved cutover."""

    dry_run: bool
    target_changed: bool
    schema_before: int
    schema_after: int
    backup: BackupPair
    rehearsal: RehearsalReport


@dataclass(frozen=True)
class SourceFingerprint:
    """Content evidence for the configured DB bundle and raw archive tree."""

    db_bundle: dict[str, dict[str, int | str] | None]
    raw_exists: bool
    raw_file_count: int
    raw_bytes: int
    raw_sha256: str


@dataclass(frozen=True)
class CopyRehearsalEvidence:
    """Upgrade evidence collected without locking or writing beside the source."""

    workspace: Path
    copy_path: Path
    source_before: SourceFingerprint
    source_after: SourceFingerprint
    source_unchanged: bool
    upgrade: UpgradeReport
