"""Plan and safely apply Garmin running-cadence projection repairs.

The repair is deliberately separate from schema migration and normal sync. Raw
stream captures are authoritative, but an old capture may predate FIT overlays
on the same ``activity_records`` rows, so apply updates cadence only after exact
timestamp alignment. Heuristic, non-raw candidates are report-only.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

from opentrainer.archive.repository import safe_archive_path, sha256_file
from opentrainer.db.analysis_snapshots import mark_source_data_changed
from opentrainer.db.migrate import readonly_connection
from opentrainer.parsers.activity import (
    ACTIVITY_STREAMS_PARSER_VERSION,
    GARMIN_STRIDE_CADENCE_SPORTS,
    parse_api_streams,
)

_SOURCE_ACTIVITY_ID = re.compile(r"(?:activity-streams-|activity:)(\d+)")
_RATIO_MIN = 1.8
_RATIO_MAX = 2.2
_MAX_PROPOSED_CADENCE = 260.0


@dataclass(frozen=True)
class CadenceRepairItem:
    activity_id: int
    source_activity_id: str
    sport: str
    action: str
    reason: str
    record_count: int
    cadence_count: int
    changed_record_count: int
    archive_capture_id: int | None
    current_median_spm: float | None
    proposed_median_spm: float | None
    summary_cadence_spm: float | None
    summary_stream_ratio: float | None


@dataclass(frozen=True)
class CadenceRepairReport:
    dry_run: bool
    items: tuple[CadenceRepairItem, ...]
    changed_activities: int = 0
    changed_records: int = 0

    @property
    def action_counts(self) -> dict[str, int]:
        return dict(sorted(Counter(item.action for item in self.items).items()))


@dataclass(frozen=True)
class _Capture:
    id: int
    sha256: str
    path: Path


@dataclass(frozen=True)
class _Change:
    timestamp: str
    before: int | float | None
    after: int | float | None


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _positive_median(values: list[Any]) -> float | None:
    numeric = [value for item in values if (value := _number(item)) is not None and value > 0]
    return float(median(numeric)) if numeric else None


def _same(first: Any, second: Any) -> bool:
    if first is None or second is None:
        return first is second
    left = _number(first)
    right = _number(second)
    return left is not None and right is not None and abs(left - right) <= 1e-9


def _stream_captures(
    conn: sqlite3.Connection,
    raw_dir: Path,
) -> dict[str, _Capture]:
    rows = conn.execute(
        """
        SELECT c.id, c.source_key, c.captured_at, c.blob_sha256, b.relative_path
        FROM archive_captures c
        JOIN archive_blobs b ON b.sha256 = c.blob_sha256
        WHERE c.domain = 'activity_streams'
        ORDER BY c.captured_at, c.id
        """
    ).fetchall()
    captures: dict[str, _Capture] = {}
    for capture_id, source_key, _captured_at, blob_sha256, relative_path in rows:
        match = _SOURCE_ACTIVITY_ID.search(str(source_key))
        if match is None:
            continue
        captures[match.group(1)] = _Capture(
            id=int(capture_id),
            sha256=str(blob_sha256),
            path=safe_archive_path(raw_dir, str(relative_path)),
        )
    return captures


def _load_payload(capture: _Capture) -> dict[str, Any]:
    try:
        if capture.path.is_symlink() or not capture.path.is_file():
            raise ValueError("archive stream payload is missing or unsafe")
        if sha256_file(capture.path) != capture.sha256:
            raise ValueError("archive stream payload checksum does not match its capture")
        payload = json.loads(capture.path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("archive stream payload is not valid UTF-8 JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("archive stream payload root is not an object")
    return payload


def _missing_capture_item(
    *,
    activity_id: int,
    source_activity_id: str,
    sport: str,
    summary: float | None,
    records: list[tuple[str, Any]],
) -> CadenceRepairItem:
    current_median = _positive_median([cadence for _timestamp, cadence in records])
    ratio = (
        summary / current_median
        if summary is not None and current_median is not None and current_median > 0
        else None
    )
    doubled_median = current_median * 2 if current_median is not None else None
    inferred = (
        sport in GARMIN_STRIDE_CADENCE_SPORTS
        and ratio is not None
        and _RATIO_MIN <= ratio <= _RATIO_MAX
        and doubled_median is not None
        and doubled_median <= _MAX_PROPOSED_CADENCE
    )
    return CadenceRepairItem(
        activity_id=activity_id,
        source_activity_id=source_activity_id,
        sport=sport,
        action="inferred_candidate" if inferred else "missing_capture",
        reason=(
            "summary_to_stream_ratio_supports_double_but_requires_separate_approval"
            if inferred
            else "no_authoritative_activity_stream_capture"
        ),
        record_count=len(records),
        cadence_count=sum(cadence is not None for _timestamp, cadence in records),
        changed_record_count=(
            sum(cadence is not None for _timestamp, cadence in records) if inferred else 0
        ),
        archive_capture_id=None,
        current_median_spm=current_median,
        proposed_median_spm=doubled_median if inferred else None,
        summary_cadence_spm=summary,
        summary_stream_ratio=ratio,
    )


def _inspect_activity(
    conn: sqlite3.Connection,
    captures: dict[str, _Capture],
    row: tuple[Any, ...],
) -> tuple[CadenceRepairItem, tuple[_Change, ...]]:
    activity_id = int(row[0])
    source_activity_id = str(row[1])
    sport = str(row[2])
    summary = _number(row[3])
    records = [
        (str(timestamp), cadence)
        for timestamp, cadence in conn.execute(
            "SELECT timestamp, cadence_spm FROM activity_records "
            "WHERE activity_id = ? ORDER BY timestamp",
            (activity_id,),
        ).fetchall()
    ]
    if sport not in GARMIN_STRIDE_CADENCE_SPORTS:
        return (
            CadenceRepairItem(
                activity_id=activity_id,
                source_activity_id=source_activity_id,
                sport=sport,
                action="unsupported_sport",
                reason="cadence_multiplier_is_not_valid_for_this_sport",
                record_count=len(records),
                cadence_count=sum(cadence is not None for _timestamp, cadence in records),
                changed_record_count=0,
                archive_capture_id=None,
                current_median_spm=_positive_median(
                    [cadence for _timestamp, cadence in records]
                ),
                proposed_median_spm=None,
                summary_cadence_spm=summary,
                summary_stream_ratio=None,
            ),
            (),
        )

    capture = captures.get(source_activity_id)
    if capture is None:
        return (
            _missing_capture_item(
                activity_id=activity_id,
                source_activity_id=source_activity_id,
                sport=sport,
                summary=summary,
                records=records,
            ),
            (),
        )

    try:
        parsed = list(parse_api_streams(_load_payload(capture), sport=sport))
    except (TypeError, ValueError) as exc:
        return (
            CadenceRepairItem(
                activity_id=activity_id,
                source_activity_id=source_activity_id,
                sport=sport,
                action="invalid_capture",
                reason=str(exc),
                record_count=len(records),
                cadence_count=sum(cadence is not None for _timestamp, cadence in records),
                changed_record_count=0,
                archive_capture_id=capture.id,
                current_median_spm=_positive_median(
                    [cadence for _timestamp, cadence in records]
                ),
                proposed_median_spm=None,
                summary_cadence_spm=summary,
                summary_stream_ratio=None,
            ),
            (),
        )

    parsed_rows = [(str(item["timestamp"]), item.get("cadence_spm")) for item in parsed]
    if (
        len(parsed_rows) != len(records)
        or len({timestamp for timestamp, _cadence in parsed_rows}) != len(parsed_rows)
        or [timestamp for timestamp, _cadence in parsed_rows]
        != [timestamp for timestamp, _cadence in records]
    ):
        return (
            CadenceRepairItem(
                activity_id=activity_id,
                source_activity_id=source_activity_id,
                sport=sport,
                action="timestamp_mismatch",
                reason="raw_and_projection_timestamps_do_not_align_exactly",
                record_count=len(records),
                cadence_count=sum(cadence is not None for _timestamp, cadence in records),
                changed_record_count=0,
                archive_capture_id=capture.id,
                current_median_spm=_positive_median(
                    [cadence for _timestamp, cadence in records]
                ),
                proposed_median_spm=_positive_median(
                    [cadence for _timestamp, cadence in parsed_rows]
                ),
                summary_cadence_spm=summary,
                summary_stream_ratio=None,
            ),
            (),
        )

    changes = tuple(
        _Change(timestamp=timestamp, before=current, after=proposed)
        for (timestamp, current), (_parsed_timestamp, proposed) in zip(
            records,
            parsed_rows,
            strict=True,
        )
        if proposed is not None and not _same(current, proposed)
    )
    current_median = _positive_median([cadence for _timestamp, cadence in records])
    proposed_median = _positive_median([cadence for _timestamp, cadence in parsed_rows])
    ratio = (
        summary / current_median
        if summary is not None and current_median is not None and current_median > 0
        else None
    )
    return (
        CadenceRepairItem(
            activity_id=activity_id,
            source_activity_id=source_activity_id,
            sport=sport,
            action="raw_update" if changes else "unchanged",
            reason=(
                "authoritative_raw_capture_changes_cadence"
                if changes
                else "projection_already_matches_current_parser"
            ),
            record_count=len(records),
            cadence_count=sum(cadence is not None for _timestamp, cadence in records),
            changed_record_count=len(changes),
            archive_capture_id=capture.id,
            current_median_spm=current_median,
            proposed_median_spm=proposed_median,
            summary_cadence_spm=summary,
            summary_stream_ratio=ratio,
        ),
        changes,
    )


def _activity_rows(conn: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return conn.execute(
        """
        SELECT a.id, a.source_activity_id, a.sport, a.avg_cadence_spm
        FROM activities a
        WHERE a.source = 'garmin'
          AND a.source_activity_id IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM activity_records r
              WHERE r.activity_id = a.id AND r.cadence_spm IS NOT NULL
          )
        ORDER BY a.id
        """
    ).fetchall()


def plan_cadence_repair(*, db_path: Path, raw_dir: Path) -> CadenceRepairReport:
    """Return an evidence-only report without writing DB or archive files."""

    with readonly_connection(db_path) as conn:
        captures = _stream_captures(conn, raw_dir)
        items = tuple(
            _inspect_activity(conn, captures, row)[0]
            for row in _activity_rows(conn)
        )
    return CadenceRepairReport(dry_run=True, items=items)


def apply_cadence_repair(*, db_path: Path, raw_dir: Path) -> CadenceRepairReport:
    """Apply raw-backed cadence-only changes; heuristics remain report-only."""

    items: list[CadenceRepairItem] = []
    changed_activities = 0
    changed_records = 0
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        captures = _stream_captures(conn, raw_dir)
        for row in _activity_rows(conn):
            item, changes = _inspect_activity(conn, captures, row)
            if item.action != "raw_update":
                items.append(item)
                continue
            savepoint = f"cadence_repair_{item.activity_id}"
            conn.execute(f"SAVEPOINT {savepoint}")
            try:
                for change in changes:
                    cursor = conn.execute(
                        "UPDATE activity_records SET cadence_spm = ? "
                        "WHERE activity_id = ? AND timestamp = ? AND cadence_spm IS ?",
                        (
                            change.after,
                            item.activity_id,
                            change.timestamp,
                            change.before,
                        ),
                    )
                    if cursor.rowcount != 1:
                        raise RuntimeError("cadence projection changed during repair")
                now = datetime.now(UTC).isoformat()
                coverage = conn.execute(
                    "UPDATE activity_data_coverage "
                    "SET state = 'complete', source = 'garmin_api', "
                    "item_count = ?, checked_at = ?, last_success_at = ?, "
                    "error_code = NULL, error_message = NULL, "
                    "archive_capture_id = ?, parser_version = ? "
                    "WHERE activity_id = ? AND domain = 'records'",
                    (
                        item.record_count,
                        now,
                        now,
                        item.archive_capture_id,
                        ACTIVITY_STREAMS_PARSER_VERSION,
                        item.activity_id,
                    ),
                )
                if coverage.rowcount == 0:
                    conn.execute(
                        """
                        INSERT INTO activity_data_coverage (
                            activity_id, domain, state, source, item_count,
                            checked_at, last_success_at, archive_capture_id,
                            parser_version
                        ) VALUES (?, 'records', 'complete', 'garmin_api', ?, ?, ?, ?, ?)
                        """,
                        (
                            item.activity_id,
                            item.record_count,
                            now,
                            now,
                            item.archive_capture_id,
                            ACTIVITY_STREAMS_PARSER_VERSION,
                        ),
                    )
                conn.execute(f"RELEASE {savepoint}")
            except Exception as exc:  # one damaged activity must not corrupt peers
                conn.execute(f"ROLLBACK TO {savepoint}")
                conn.execute(f"RELEASE {savepoint}")
                items.append(replace(item, action="failed", reason=str(exc)[:500]))
                continue
            changed_activities += 1
            changed_records += len(changes)
            items.append(replace(item, action="applied"))

        if changed_activities:
            mark_source_data_changed(conn)
        conn.commit()

    return CadenceRepairReport(
        dry_run=False,
        items=tuple(items),
        changed_activities=changed_activities,
        changed_records=changed_records,
    )
