"""Pull Garmin lactate-threshold data into lt_estimates (method='garmin').

Two sources: a per-day LT-speed history (range endpoint, <=366-day windows) and a
current snapshot (latest endpoint) that additionally carries LTHR and FTP. We write
history first, then the latest snapshot, so the snapshot's richer row wins for its date.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from opentrainer.archive.repository import ArchiveCapture, ArchiveRepository
from opentrainer.parsers.lactate_threshold import (
    LACTATE_THRESHOLD_LATEST_PARSER_VERSION,
    parse_lactate_threshold_latest_rows,
    parse_lactate_threshold_range,
)
from opentrainer.sync.raw_store import capture_api_json
from opentrainer.sync.upsert import replace_lt_estimate

_MAX_RANGE_DAYS = 366


def date_chunks(
    start: date, end: date, max_days: int = _MAX_RANGE_DAYS
) -> Iterator[tuple[date, date]]:
    """Yield contiguous [s, e] windows no longer than `max_days` (inclusive bounds)."""
    cur = start
    while cur <= end:
        chunk_end = min(end, cur + timedelta(days=max_days - 1))
        yield (cur, chunk_end)
        cur = chunk_end + timedelta(days=1)


def sync_lactate_threshold(
    conn: sqlite3.Connection,
    api: Any,
    *,
    raw_dir: Path,
    since: date,
    through: date,
) -> int:
    """Capture then project Garmin LT history and latest snapshot."""

    repository = ArchiveRepository(conn, raw_dir)
    n = 0
    for s, e in date_chunks(since, through):
        payload = api.get_lactate_threshold_range(s, e)
        registration = capture_api_json(
            conn,
            raw_dir,
            endpoint=f"lactate-threshold-range-{s.isoformat()}-{e.isoformat()}",
            day=e,
            payload=payload,
            domain="lactate_threshold_range",
            source_key=f"range:{s.isoformat()}:{e.isoformat()}",
            parser_name="lactate_threshold_range",
            parser_version="1",
            coverage_start=s.isoformat(),
            coverage_end=e.isoformat(),
        )

        def project_range(
            _capture: ArchiveCapture,
            response: Any = payload,
        ) -> int:
            return project_lactate_threshold_range_payload(conn, response)

        outcome = repository.project_capture(
            registration.capture,
            project_range,
            raise_on_error=True,
        )
        n += int(outcome.value or 0)

    latest_payload = api.get_lactate_threshold_latest()
    registration = capture_api_json(
        conn,
        raw_dir,
        endpoint=f"lactate-threshold-latest-{through.isoformat()}",
        day=through,
        payload=latest_payload,
        domain="lactate_threshold_latest",
        source_key=f"latest:{through.isoformat()}",
        parser_name="lactate_threshold_latest",
        parser_version=LACTATE_THRESHOLD_LATEST_PARSER_VERSION,
        coverage_start=through.isoformat(),
        coverage_end=through.isoformat(),
    )
    outcome = repository.project_capture(
        registration.capture,
        lambda _capture: project_lactate_threshold_latest_payload(
            conn,
            latest_payload,
        ),
        raise_on_error=True,
    )
    n += int(outcome.value or 0)
    return n


def project_lactate_threshold_range_payload(
    conn: sqlite3.Connection,
    payload: Any,
) -> int:
    """Project one archived LT range response."""

    count = 0
    for row in parse_lactate_threshold_range(payload):
        replace_lt_estimate(conn, row)
        count += 1
    return count


def project_lactate_threshold_latest_payload(
    conn: sqlite3.Connection,
    payload: Any,
) -> int:
    """Project one archived current LT snapshot."""

    rows = parse_lactate_threshold_latest_rows(payload)
    for row in rows:
        replace_lt_estimate(conn, row)
    return len(rows)
