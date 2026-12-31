"""Backfill HR time-in-zone rows for activities missing them.

Unlike the per-second stream backfill this fetches one tiny JSON (~5 zone
dicts) per activity. Newest-first so an interrupted run still covers the
analytically useful recent window. Activities whose zone capture was
successfully parsed are never re-fetched, so empty responses converge instead
of being retried forever; failed captures remain independently retryable.
"""

from __future__ import annotations

import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import closing
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any

from opentrainer.archive.repository import ArchiveRepository
from opentrainer.parsers.activity import parse_api_zones
from opentrainer.sync.backfill_streams import _set_coverage
from opentrainer.sync.raw_store import capture_api_json
from opentrainer.sync.retry import with_backoff
from opentrainer.sync.streams import write_activity_zones


def activities_missing_hr_zones(
    conn: sqlite3.Connection, since: date | None = None
) -> list[tuple[int, int, str]]:
    """(db_id, garmin activity id, start_time) lacking 'hr' zone rows, newest first.

    Skips activities without avg_hr (no HR recorded -> the endpoint has nothing)
    and activities whose hr-zones payload was already fetched (raw_files entry),
    so empty-zone activities are not re-fetched on every run.
    """
    params: list = []
    since_sql = ""
    if since is not None:
        since_sql = "AND a.start_time >= ?"
        params.append(since.isoformat())
    rows = conn.execute(
        f"""
        SELECT a.id, CAST(a.source_activity_id AS INTEGER), a.start_time
        FROM activities a
        LEFT JOIN activity_zones z ON z.activity_id = a.id AND z.zone_type = 'hr'
        WHERE z.activity_id IS NULL
          AND a.source = 'garmin' AND a.source_activity_id IS NOT NULL
          AND a.avg_hr IS NOT NULL
          {since_sql}
          AND NOT EXISTS (
            SELECT 1 FROM archive_captures c
            WHERE c.domain = 'activity_zones'
              AND c.source_key = 'activity:' || a.source_activity_id
              AND c.parse_status = 'parsed'
          )
          AND NOT EXISTS (
            SELECT 1 FROM raw_files rf
            WHERE rf.path LIKE '%hr-zones-' || a.source_activity_id || '-%'
              AND NOT EXISTS (
                SELECT 1 FROM archive_captures c
                WHERE c.domain = 'activity_zones'
                  AND c.source_key = 'activity:' || a.source_activity_id
              )
          )
        ORDER BY a.start_time DESC
        """,
        params,
    ).fetchall()
    return [(int(i), int(g), str(s)) for i, g, s in rows]


def fetch_and_store_zones(
    conn: sqlite3.Connection,
    raw_dir: Path,
    api: Any,
    db_id: int,
    gid: int,
    day: date,
) -> int:
    """Fetch one activity's HR zones, persist raw JSON, write rows. Returns #zones."""
    payload = api.get_activity_hr_zones(gid)
    registration = capture_api_json(
        conn,
        raw_dir,
        endpoint=f"hr-zones-{gid}",
        day=day,
        payload=payload or [],
        domain="activity_zones",
        source_key=f"activity:{gid}",
        parser_name="activity_hr_zones",
        parser_version="1",
        metadata={"source": "garmin", "source_activity_id": str(gid)},
    )
    repository = ArchiveRepository(conn, raw_dir)
    try:
        outcome = repository.project_capture(
            registration.capture,
            lambda _capture: write_activity_zones(
                conn,
                db_id,
                parse_api_zones(payload or []),
                commit=False,
            ),
            raise_on_error=True,
        )
    except Exception as exc:
        _set_coverage(
            conn,
            db_id,
            "zones",
            "failed",
            error=exc,
            archive_capture_id=registration.capture.id,
            parser_version="1",
        )
        raise
    assert outcome.value is not None
    _set_coverage(
        conn,
        db_id,
        "zones",
        "complete" if outcome.value else "not_provided",
        item_count=int(outcome.value),
        archive_capture_id=registration.capture.id,
        parser_version="1",
    )
    return int(outcome.value)


def run_backfill_zones(
    *,
    db_path: Path,
    raw_dir: Path,
    api: Any,
    limit: int | None = None,
    since: date | None = None,
    sleep_s: float = 2.0,
    sleeper: Callable[[float], None] = time.sleep,
) -> int:
    """Fetch + store HR zones for missing activities. Returns #activities done."""
    done = 0
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        targets = activities_missing_hr_zones(conn, since)
        if limit is not None:
            targets = targets[:limit]
        total = len(targets)
        for n, (db_id, gid, start_time) in enumerate(targets, 1):
            try:
                day = date.fromisoformat(start_time[:10])
            except ValueError:
                day = date.today()
            try:
                payload = with_backoff(partial(api.get_activity_hr_zones, gid))
                # Pass the already-fetched response through a tiny adapter so
                # capture still happens before parsing without a second API call.
                class _PayloadAPI:
                    @staticmethod
                    def get_activity_hr_zones(
                        _gid: int,
                        response: Any = payload,
                    ) -> Any:
                        return response

                n_zones = fetch_and_store_zones(
                    conn,
                    raw_dir,
                    _PayloadAPI(),
                    db_id,
                    gid,
                    day,
                )
                done += 1
                print(f"[{n}/{total}] activity {gid}: {n_zones} zones", file=sys.stderr)
            except Exception as e:  # one bad activity must not abort the run
                print(f"[{n}/{total}] skip activity {gid}: {e}", file=sys.stderr)
            sleeper(sleep_s)
    return done
