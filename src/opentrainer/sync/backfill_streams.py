"""Backfill per-second streams / laps / zones for activities missing them.

Idempotent: targets only activities with no activity_records rows, so re-running
resumes where it left off. Rate-limit aware via with_backoff + an inter-activity
sleep. Safe to chunk with `limit`.
"""

from __future__ import annotations

import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from opentrainer.archive.repository import ArchiveRepository
from opentrainer.parsers.activity import (
    ACTIVITY_STREAMS_PARSER_VERSION,
    parse_api_laps,
    parse_api_streams,
    parse_api_zones,
    summarise_api_streams,
)
from opentrainer.sync.raw_store import capture_api_json
from opentrainer.sync.retry import with_backoff
from opentrainer.sync.streams import (
    SourceWriteCount,
    write_activity_laps,
    write_activity_records,
    write_activity_zones,
)

_TERMINAL_COVERAGE = ("present", "complete", "not_provided")


class StreamComponentsIncomplete(RuntimeError):
    """One or more independently retryable activity components failed."""

    def __init__(self, errors: list[str], *, changed: bool) -> None:
        super().__init__("; ".join(errors))
        self.changed = changed


class ActivityComponentIncomplete(RuntimeError):
    """One activity component remains retryable after its item attempt."""

    def __init__(self, component: str, error: Exception | str, *, changed: bool) -> None:
        super().__init__(f"{component}: {error}")
        self.component = component
        self.changed = changed


def apply_stream_summary(conn, activity_id: int, payload: dict) -> None:
    """Write the activity-level values that only exist inside the stream.

    Performance condition has no other source — it is absent from the activity
    summary, which is why that column has never held a value. Fill-only: a
    stream without the series leaves whatever is stored alone rather than
    blanking it.
    """
    summary = summarise_api_streams(payload)
    if not summary:
        return
    assignments = ", ".join(f"{column} = COALESCE({column}, ?)" for column in summary)
    conn.execute(
        f"UPDATE activities SET {assignments} WHERE id = ?",  # noqa: S608 - fixed names
        (*summary.values(), activity_id),
    )


def activities_missing_streams(conn: sqlite3.Connection) -> list[tuple[int, int]]:
    """Activities with any records/laps/zones domain still retryable."""
    rows = conn.execute(
        """
        SELECT a.id, CAST(a.source_activity_id AS INTEGER)
        FROM activities a
        WHERE a.source = 'garmin' AND a.source_activity_id IS NOT NULL
          AND (
              NOT EXISTS (
                  SELECT 1 FROM activity_data_coverage c
                  WHERE c.activity_id = a.id AND c.domain = 'records'
                    AND c.state IN ('present', 'complete', 'not_provided')
              )
              OR NOT EXISTS (
                  SELECT 1 FROM activity_data_coverage c
                  WHERE c.activity_id = a.id AND c.domain = 'laps'
                    AND c.state IN ('present', 'complete', 'not_provided')
              )
              OR NOT EXISTS (
                  SELECT 1 FROM activity_data_coverage c
                  WHERE c.activity_id = a.id AND c.domain = 'zones'
                    AND c.state IN ('present', 'complete', 'not_provided')
              )
          )
        ORDER BY a.start_time
        """
    ).fetchall()
    return [(int(i), int(g)) for i, g in rows]


def _coverage_state(
    conn: sqlite3.Connection,
    activity_id: int,
    domain: str,
) -> str | None:
    row = conn.execute(
        "SELECT state FROM activity_data_coverage "
        "WHERE activity_id = ? AND domain = ?",
        (activity_id, domain),
    ).fetchone()
    return str(row[0]) if row is not None else None


def _needs_component(
    conn: sqlite3.Connection,
    activity_id: int,
    domain: str,
) -> bool:
    state = _coverage_state(conn, activity_id, domain)
    if state in _TERMINAL_COVERAGE:
        return False
    if state is None:
        table = {
            "records": "activity_records",
            "laps": "activity_laps",
            "zones": "activity_zones",
        }[domain]
        row = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE activity_id = ?",
            (activity_id,),
        ).fetchone()
        count = int(row[0]) if row is not None else 0
        if count:
            _set_coverage(
                conn,
                activity_id,
                domain,
                "present",
                item_count=count,
                source="legacy_projection",
            )
            return False
    return True


def _set_coverage(
    conn: sqlite3.Connection,
    activity_id: int,
    domain: str,
    state: str,
    *,
    item_count: int = 0,
    error: Exception | None = None,
    source: str = "garmin_api",
    archive_capture_id: int | None = None,
    parser_version: str | None = None,
    commit: bool = True,
) -> None:
    now = datetime.now(UTC).isoformat()
    success = state in _TERMINAL_COVERAGE
    conn.execute(
        """
        INSERT INTO activity_data_coverage (
            activity_id, domain, state, source, item_count, checked_at,
            last_success_at, error_code, error_message, archive_capture_id,
            parser_version
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(activity_id, domain) DO UPDATE SET
            state = excluded.state,
            source = excluded.source,
            item_count = excluded.item_count,
            checked_at = excluded.checked_at,
            last_success_at = excluded.last_success_at,
            error_code = excluded.error_code,
            error_message = excluded.error_message,
            archive_capture_id = excluded.archive_capture_id,
            parser_version = excluded.parser_version
        """,
        (
            activity_id,
            domain,
            state,
            source,
            item_count,
            now,
            now if success else None,
            type(error).__name__ if error is not None else None,
            str(error)[:500] if error is not None else None,
            archive_capture_id,
            parser_version,
        ),
    )
    if commit:
        conn.commit()


def _component_count(
    conn: sqlite3.Connection,
    activity_id: int,
    component: str,
) -> int:
    table = {
        "records": "activity_records",
        "laps": "activity_laps",
        "zones": "activity_zones",
    }[component]
    row = conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE activity_id = ?",
        (activity_id,),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def fetch_and_store_activity_component(
    conn: sqlite3.Connection,
    api: Any,
    db_id: int,
    gid: int,
    component: str,
    *,
    raw_dir: Path,
) -> SourceWriteCount:
    """Fetch exactly one independently durable activity component."""

    if component not in {"records", "laps", "zones"}:
        raise ValueError(f"unsupported activity component: {component}")
    if not _needs_component(conn, db_id, component):
        return SourceWriteCount(
            _component_count(conn, db_id, component),
            changed=False,
        )

    activity_row = conn.execute(
        "SELECT substr(start_time, 1, 10), sport FROM activities WHERE id = ?",
        (db_id,),
    ).fetchone()
    try:
        activity_day = date.fromisoformat(str(activity_row[0]))
    except (TypeError, ValueError):
        activity_day = date.today()
    activity_sport = (
        str(activity_row[1])
        if activity_row is not None and activity_row[1] is not None
        else None
    )
    repository = ArchiveRepository(conn, raw_dir)
    _set_coverage(conn, db_id, component, "pending")
    capture_id: int | None = None
    parser_version = (
        ACTIVITY_STREAMS_PARSER_VERSION if component == "records" else "1"
    )

    try:
        if component == "records":
            streams = with_backoff(lambda: api.get_activity_streams(gid))
            endpoint = f"activity-streams-{gid}"
            archive_domain = "activity_streams"
            parser_name = "activity_streams"
            parser_version = ACTIVITY_STREAMS_PARSER_VERSION
            payload = streams

            def projector(_capture: object) -> SourceWriteCount:
                apply_stream_summary(conn, db_id, streams)
                return write_activity_records(
                    conn,
                    db_id,
                    list(parse_api_streams(streams, sport=activity_sport)),
                    commit=False,
                )

        elif component == "laps":
            payload = with_backoff(lambda: api.get_activity_typed_splits(gid))
            endpoint = f"activity-typed-splits-{gid}"
            archive_domain = "activity_laps"
            parser_name = "activity_typed_splits"
            parser_version = "1"

            def projector(_capture: object) -> SourceWriteCount:
                laps = [
                    {
                        **lap,
                        "source": "garmin_api",
                        "archive_capture_id": capture_id,
                    }
                    for lap in parse_api_laps(payload)
                ]
                return write_activity_laps(
                    conn,
                    db_id,
                    laps,
                    commit=False,
                )

        else:
            payload = with_backoff(lambda: api.get_activity_hr_zones(gid))
            endpoint = f"activity-zones-{gid}"
            archive_domain = "activity_zones"
            parser_name = "activity_hr_zones"
            parser_version = "1"

            def projector(_capture: object) -> SourceWriteCount:
                return write_activity_zones(
                    conn,
                    db_id,
                    parse_api_zones(payload),
                    commit=False,
                )

        registration = capture_api_json(
            conn,
            raw_dir,
            endpoint=endpoint,
            day=activity_day,
            payload=payload,
            domain=archive_domain,
            source_key=f"activity:{gid}",
            parser_name=parser_name,
            parser_version=parser_version,
            metadata={"source": "garmin", "source_activity_id": str(gid)},
        )
        capture_id = registration.capture.id
        outcome = repository.project_capture(
            registration.capture,
            projector,
            raise_on_error=True,
        )
        assert outcome.value is not None
        result = outcome.value
    except Exception as exc:
        _set_coverage(
            conn,
            db_id,
            component,
            "failed",
            error=exc,
            archive_capture_id=capture_id,
            parser_version=parser_version,
        )
        raise ActivityComponentIncomplete(
            component,
            exc,
            changed=bool(getattr(exc, "changed", False)),
        ) from exc

    empty_is_terminal = component == "laps"
    coverage_state = (
        "complete"
        if result
        else "not_provided"
        if empty_is_terminal
        else "partial"
    )
    _set_coverage(
        conn,
        db_id,
        component,
        coverage_state,
        item_count=int(result),
        archive_capture_id=capture_id,
        parser_version=parser_version,
    )
    if coverage_state == "partial":
        raise ActivityComponentIncomplete(
            component,
            "payload projected no rows",
            changed=result.changed,
        )
    return result


def fetch_and_store_streams(
    conn: sqlite3.Connection,
    api: Any,
    db_id: int,
    gid: int,
    *,
    raw_dir: Path,
) -> int:
    """Fetch independently missing records/laps/zones for one activity.

    A successful records fetch never suppresses a failed/missing laps retry.
    Coverage is committed at each component boundary so resume survives a
    process crash. Existing terminal coverage is not fetched again.
    """

    errors: list[str] = []
    changed = False
    records_count = _component_count(conn, db_id, "records")
    for component in ("records", "laps", "zones"):
        try:
            result = fetch_and_store_activity_component(
                conn,
                api,
                db_id,
                gid,
                component,
                raw_dir=raw_dir,
            )
            changed = changed or result.changed
            if component == "records":
                records_count = int(result)
        except ActivityComponentIncomplete as exc:
            changed = changed or exc.changed
            errors.append(str(exc))

    if errors:
        raise StreamComponentsIncomplete(errors, changed=changed)
    return SourceWriteCount(records_count, changed=changed)


def run_backfill(
    *,
    db_path: Path,
    raw_dir: Path,
    api: Any,
    limit: int | None = None,
    sleep_s: float = 2.0,
    sleeper: Callable[[float], None] = time.sleep,
) -> int:
    """Fetch + store streams for missing activities. Returns #activities done."""
    done = 0
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        targets = activities_missing_streams(conn)
        if limit is not None:
            targets = targets[:limit]
        total = len(targets)
        for n, (db_id, gid) in enumerate(targets, 1):
            try:
                count = fetch_and_store_streams(
                    conn,
                    api,
                    db_id,
                    gid,
                    raw_dir=raw_dir,
                )
                done += 1
                print(f"[{n}/{total}] activity {gid}: {count} records", file=sys.stderr)
            except Exception as e:  # one bad activity must not abort the run
                print(f"[{n}/{total}] skip activity {gid}: {e}", file=sys.stderr)
            sleeper(sleep_s)
    return done
