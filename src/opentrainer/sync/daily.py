"""Daily API sync orchestrator.

Pulls activities since `since`, daily wellness / HRV / training status /
intraday HR/stress/SpO2 / PRs / badges for each day in [since, through].
Writes raw JSON to disk and UPSERTs parsed rows.
"""

from __future__ import annotations

import json
import math
import sqlite3
import sys
from collections.abc import Callable, Collection
from contextlib import closing
from datetime import UTC, date, datetime, timedelta, tzinfo
from functools import partial
from pathlib import Path
from typing import Any

from opentrainer.analysis import constants as C
from opentrainer.archive.repository import ArchiveCapture, ArchiveRepository
from opentrainer.parsers.activity import parse_api_activity
from opentrainer.parsers.hrv import parse_hrv_nightly
from opentrainer.parsers.training_status import (
    is_empty_training_status_row,
    parse_training_status,
)
from opentrainer.parsers.wellness import parse_api_sleep, parse_daily_wellness
from opentrainer.sources.garmin_api import (
    extract_hr_values,
    extract_spo2_values,
    extract_stress_values,
)
from opentrainer.sources.identity import (
    activity_conflict_keys,
    normalise_identity,
)
from opentrainer.sync.backfill_ftp import recompute_one
from opentrainer.sync.backfill_streams import fetch_and_store_streams
from opentrainer.sync.lactate_threshold import sync_lactate_threshold
from opentrainer.sync.raw_store import capture_api_json
from opentrainer.sync.retry import with_backoff
from opentrainer.sync.upsert import Source, upsert_row

_MAX_RECORDED_ERRORS = 100
_MAX_ERROR_TEXT = 500

DAILY_SYNC_DOMAINS: frozenset[str] = frozenset(
    {
        "activities",
        "wellness",
        "sleep",
        "hrv",
        "training_status",
        "intraday_hr",
        "intraday_stress",
        "intraday_spo2",
        "lactate_threshold",
        "personal_records",
        "badges",
    }
)

DAILY_DATE_DOMAINS: tuple[str, ...] = (
    "wellness",
    "sleep",
    "hrv",
    "training_status",
    "intraday_hr",
    "intraday_stress",
    "intraday_spo2",
)

_API_METHOD_DOMAINS: dict[str, str] = {
    "get_activities_since": "activities",
    "get_daily_wellness": "wellness",
    "get_sleep": "sleep",
    "get_hrv": "hrv",
    "get_training_status": "training_status",
    "get_intraday_hr": "intraday_hr",
    "get_intraday_stress": "intraday_stress",
    "get_intraday_spo2": "intraday_spo2",
}


class _DomainFilteredAPI:
    """Expose no-op fetchers for daily domains outside the selected item."""

    def __init__(self, api: Any, selected: frozenset[str]) -> None:
        self._api = api
        self._selected = selected

    def __getattr__(self, name: str) -> Any:
        domain = _API_METHOD_DOMAINS.get(name)
        if domain is None or domain in self._selected:
            try:
                return getattr(self._api, name)
            except AttributeError:
                # The sleep endpoint was added after the initial API adapter.
                # Treat an older injected adapter as no data while production's
                # GarminAPI implements the method normally.
                if name == "get_sleep":
                    return lambda *_args, **_kwargs: None
                raise
        if name == "get_activities_since":
            return lambda *_args, **_kwargs: []
        return lambda *_args, **_kwargs: None


def _selected_domains(domains: Collection[str] | None) -> frozenset[str]:
    selected = DAILY_SYNC_DOMAINS if domains is None else frozenset(domains)
    unknown = selected - DAILY_SYNC_DOMAINS
    if unknown:
        raise ValueError(f"unknown daily sync domain(s): {', '.join(sorted(unknown))}")
    if not selected:
        raise ValueError("at least one daily sync domain is required")
    return selected


class DailySyncResult(int):
    """Integer-compatible sync result with source-change metadata."""

    changed: bool
    status: str
    error: str | None
    activity_ids: tuple[int, ...]

    def __new__(
        cls,
        items: int,
        *,
        changed: bool = False,
        status: str = "success",
        error: str | None = None,
        activity_ids: Collection[int] = (),
    ) -> DailySyncResult:
        result = int.__new__(cls, items)
        result.changed = changed
        result.status = status
        result.error = error
        result.activity_ids = tuple(dict.fromkeys(int(value) for value in activity_ids))
        return result


class _SyncIssues:
    """Collect bounded, structured diagnostics for recoverable sync failures."""

    def __init__(self) -> None:
        self.total = 0
        self.entries: list[dict[str, Any]] = []

    def add(self, endpoint: str, error: Exception | str, **context: Any) -> None:
        self.total += 1
        message = str(error).strip() or type(error).__name__
        message = message[:_MAX_ERROR_TEXT]
        entry: dict[str, Any] = {
            "type": "error",
            "endpoint": endpoint,
            **context,
            "error": message,
        }
        if len(self.entries) < _MAX_RECORDED_ERRORS:
            self.entries.append(entry)

        label = " ".join(f"{key}={value}" for key, value in context.items())
        suffix = f" {label}" if label else ""
        print(f"skip {endpoint}{suffix}: {message}", file=sys.stderr)

    def notes(self) -> list[dict[str, Any]]:
        notes = list(self.entries)
        omitted = self.total - len(self.entries)
        if omitted:
            notes.append({"type": "error_summary", "omitted": omitted})
        return notes

    def summary(self) -> str | None:
        if not self.total:
            return None
        examples = []
        for entry in self.entries[:3]:
            context = entry.get("date") or entry.get("activity_id")
            label = str(entry["endpoint"])
            if context is not None:
                label += f"[{context}]"
            examples.append(f"{label}: {entry['error']}")
        summary = f"{self.total} recoverable sync error(s)"
        if examples:
            summary += ": " + "; ".join(examples)
        return summary[:2000]


# How far back an implicit sync will look for a day it never asked Garmin
# about. Resuming from "last sync minus overlap" cannot heal an outage longer
# than the overlap: a machine that was off for a week left three days that no
# later sync would ever cover, because each one resumed from the newest run.
# Only unfetched days inside this window are recovered, so the cost is bounded
# and the window is wide enough for a holiday.
GAP_LOOKBACK_DAYS = 60


def earliest_unfetched_day(
    db_path: Path,
    *,
    backfill_since: date,
    today: date,
    lookback_days: int = GAP_LOOKBACK_DAYS,
) -> date | None:
    """The oldest recent day Garmin was never asked about, if there is one.

    A day counts as a gap only when it has no wellness row *and* no capture.
    Both halves matter:

    Days that hold data are not gaps even without a capture. The capture
    archive is younger than the database, so most history was synced before
    anything recorded that it had been asked for; treating those as gaps would
    send every sync back through the whole lookback for ever.

    Days with a capture are not gaps even without data. A capture is written
    before projection and regardless of what came back, so a day Garmin
    genuinely has nothing for is recorded as asked and is never asked again.
    """

    floor = max(backfill_since, today - timedelta(days=lookback_days))
    last = today - timedelta(days=1)  # today is always in the sync range already
    if floor > last:
        return None
    try:
        with closing(sqlite3.connect(db_path)) as conn:
            known = {
                str(row[0])
                for row in conn.execute(
                    "SELECT date FROM daily_wellness WHERE date BETWEEN ? AND ? "
                    "UNION "
                    "SELECT coverage_start FROM archive_captures "
                    "WHERE domain = 'daily_wellness' AND coverage_start BETWEEN ? AND ?",
                    (floor.isoformat(), last.isoformat()) * 2,
                )
            }
    except sqlite3.OperationalError:
        # A pre-migration database has nothing to say about which days were
        # fetched, and a sync must not fail over that.
        return None

    day = floor
    while day <= last:
        if day.isoformat() not in known:
            return day
        day += timedelta(days=1)
    return None


def default_daily_sync_since(
    db_path: Path,
    *,
    backfill_since: date,
    overlap_days: int,
    today: date | None = None,
) -> date:
    """Choose the implicit daily-sync start date.

    Resume from the most recent API sync day that committed data (status
    'success' or 'partial') minus the configured overlap. Partial runs commit
    everything that succeeded, so resuming past them is safe; endpoints that
    failed retry within the overlap window. A new database (or one with only
    failed runs) starts at the configured backfill boundary. The boundary is
    never moved earlier than ``backfill_since``.

    If a recent day was never fetched at all, the start moves back to reach it.
    Otherwise an outage longer than the overlap leaves a hole that no later
    sync would ever return to — which is how three days in June 2026 went
    missing and stayed missing.
    """
    if overlap_days < 0:
        raise ValueError("overlap_days must be non-negative")
    if not db_path.exists():
        return backfill_since

    try:
        with closing(sqlite3.connect(db_path)) as conn, conn:
            hit = conn.execute(
                "SELECT COALESCE(ended_at, started_at) FROM sync_runs "
                "WHERE mode = 'api' AND status IN ('success', 'partial') "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
    except sqlite3.OperationalError:
        # A pre-migration/empty database is equivalent to no sync history.
        return backfill_since
    if hit is None or not hit[0]:
        return backfill_since

    try:
        timestamp = str(hit[0]).replace("Z", "+00:00")
        synced_at = datetime.fromisoformat(timestamp)
    except ValueError:
        return backfill_since
    sync_day = (
        synced_at.astimezone().date()
        if synced_at.tzinfo is not None
        else synced_at.date()
    )
    resolved_today = today or date.today()
    sync_day = min(sync_day, resolved_today)
    resumed = max(backfill_since, sync_day - timedelta(days=overlap_days))
    gap = earliest_unfetched_day(
        db_path, backfill_since=backfill_since, today=resolved_today
    )
    return min(resumed, gap) if gap is not None else resumed


def get_latest_api_sync_run(db_path: Path) -> dict[str, Any] | None:
    """Return the latest API sync outcome with decoded structured notes."""
    with closing(sqlite3.connect(db_path)) as conn, conn:
        hit = conn.execute(
            "SELECT status, items_synced, error, notes FROM sync_runs "
            "WHERE mode = 'api' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if hit is None:
        return None

    notes: list[dict[str, Any]] = []
    if hit[3]:
        try:
            decoded = json.loads(hit[3])
            if isinstance(decoded, list):
                notes = [entry for entry in decoded if isinstance(entry, dict)]
        except (TypeError, json.JSONDecodeError):
            # A legacy/free-form note must not make status reporting fail.
            notes = []
    return {
        "status": str(hit[0]),
        "items": int(hit[1]),
        "error": str(hit[2]) if hit[2] is not None else None,
        "notes": notes,
        "data_changed": any(
            note.get("type") == "source_change" and bool(note.get("changed"))
            for note in notes
        ),
    }


def _day_range(since: date, through: date):
    cur = since
    while cur <= through:
        yield cur
        cur = cur + timedelta(days=1)


def durable_daily_job_items(
    since: date,
    through: date,
) -> list[tuple[str, str]]:
    """Return deterministic retry boundaries for one durable daily job."""

    if since > through:
        raise ValueError("since must not be after through")
    range_key = f"{since.isoformat()}/{through.isoformat()}"
    items: list[tuple[str, str]] = [("activities", range_key)]
    for day in _day_range(since, through):
        item_key = day.isoformat()
        items.extend((domain, item_key) for domain in DAILY_DATE_DOMAINS)
    items.extend(
        [
            ("lactate_threshold", range_key),
            ("personal_records", through.isoformat()),
            ("badges", through.isoformat()),
            ("analysis", through.isoformat()),
        ]
    )
    return items


def _normalize_pr_achieved_at(
    value: Any,
    *,
    naive_tz: tzinfo = UTC,
) -> str:
    """Normalize Garmin PR timestamps to an offset-aware ISO UTC string.

    Garmin payload variants have returned ISO text as well as Unix epoch
    milliseconds.  Persisting both shapes made date ordering and reporting
    unreliable.  Naive GMT values are treated as UTC; callers can supply the
    local timezone for the local-time fallback field.
    """

    if value is None or isinstance(value, bool):
        raise ValueError("personal record has no achieved timestamp")

    def epoch_seconds(number: float) -> float:
        if not math.isfinite(number):
            raise ValueError("personal record numeric timestamp must be finite")
        absolute = abs(number)
        if absolute >= 100_000_000_000:
            return number / 1000.0
        return number

    parsed: datetime
    if isinstance(value, (int, float)):
        epoch = epoch_seconds(float(value))
        try:
            parsed = datetime.fromtimestamp(epoch, UTC)
        except (OSError, OverflowError, ValueError) as exc:
            raise ValueError("personal record timestamp is outside the supported range") from exc
    else:
        text = str(value).strip()
        if not text:
            raise ValueError("personal record has no achieved timestamp")
        try:
            numeric = float(text)
        except ValueError:
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("personal record timestamp is not ISO-8601") from exc
        else:
            numeric = epoch_seconds(numeric)
            try:
                parsed = datetime.fromtimestamp(numeric, UTC)
            except (OSError, OverflowError, ValueError) as exc:
                raise ValueError(
                    "personal record timestamp is outside the supported range"
                ) from exc

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=naive_tz)
    return parsed.astimezone(UTC).isoformat()


def project_personal_records_payload(
    conn: sqlite3.Connection,
    payload: Any,
    *,
    naive_tz: tzinfo = UTC,
) -> int:
    """Project one archived Garmin personal-record collection atomically."""

    if not isinstance(payload, list):
        raise ValueError("personal records payload must be a list")
    count = 0
    for pr in payload:
        if not isinstance(pr, dict):
            raise ValueError("personal record entry must be an object")
        gmt_value = pr.get("prStartTimeGmt")
        local_value = pr.get("prStartTimeLocal")
        achieved_at = _normalize_pr_achieved_at(
            gmt_value if gmt_value not in (None, "") else local_value,
            naive_tz=UTC if gmt_value not in (None, "") else naive_tz,
        )
        conn.execute(
            """
            INSERT INTO personal_records
                (garmin_pr_id, type, value, unit, achieved_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(garmin_pr_id) DO UPDATE SET
                type = excluded.type,
                value = excluded.value,
                unit = excluded.unit,
                achieved_at = excluded.achieved_at
            """,
            (
                pr.get("id"),
                pr.get("typeId") or pr.get("type") or "unknown",
                pr.get("value") or 0,
                pr.get("unit"),
                achieved_at,
            ),
        )
        count += 1
    return count


def project_badges_payload(conn: sqlite3.Connection, payload: Any) -> int:
    """Project one archived Garmin earned-badges collection atomically."""

    if not isinstance(payload, list):
        raise ValueError("badges payload must be a list")
    count = 0
    for badge in payload:
        if not isinstance(badge, dict):
            raise ValueError("badge entry must be an object")
        conn.execute(
            """
            INSERT INTO badges (garmin_badge_id, name, earned_at, category)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(garmin_badge_id) DO UPDATE SET
                name = excluded.name,
                earned_at = excluded.earned_at,
                category = excluded.category
            """,
            (
                badge.get("badgeId"),
                badge.get("badgeName", "unknown"),
                badge.get("badgeEarnedDate", ""),
                badge.get("badgeCategoryName"),
            ),
        )
        count += 1
    return count


def _empty_api_payload(payload: Any) -> bool:
    """Return whether Garmin explicitly reported no object for a daily domain."""

    return payload is None or payload == {}


def _project_date_payload(
    conn: sqlite3.Connection,
    payload: Any,
    *,
    domain: str,
    table: str,
    parser: Callable[[dict[str, Any]], dict[str, Any]],
    no_data_predicate: Callable[[dict[str, Any]], bool] | None = None,
    audit: list[dict] | None = None,
    follow_up: Callable[[sqlite3.Connection, dict[str, Any]], bool] | None = None,
) -> tuple[int, bool]:
    """Project one capture-backed daily response and report source mutation.

    ``follow_up`` runs a second write for fields the same payload owns under
    different rules — sleep stages are refreshed by nobody but filled by this
    sync, while the rest of the row refreshes on every pass.
    """

    if _empty_api_payload(payload):
        return 0, False
    if not isinstance(payload, dict):
        raise ValueError(f"{domain} payload must be a JSON object")
    row = parser(payload)
    if no_data_predicate is not None and no_data_predicate(row):
        return 0, False
    if not row.get("date"):
        raise ValueError(f"{domain} payload is missing date")
    changed = upsert_row(
        conn,
        table,
        row,
        ["date"],
        Source.API,
        audit=audit,
        replace_source=True,
    )
    if follow_up is not None:
        changed = follow_up(conn, payload) or changed
    return 1, changed


# Stage and duration totals the API can supply but a Sleep FIT capture
# describes better, having per-minute segments rather than rounded totals.
_FIT_PREFERRED_SLEEP_FIELDS = (
    "sleep_duration_s",
    "sleep_deep_s",
    "sleep_light_s",
    "sleep_rem_s",
    "sleep_awake_s",
)


def project_sleep_payload(
    conn: sqlite3.Connection,
    payload: Any,
    *,
    audit: list[dict] | None = None,
) -> tuple[int, bool]:
    """Project Garmin's sleep response in two passes with different ownership.

    Score, SpO2 and skin temperature are the API's own and refresh on every
    sync. Stage and duration totals are written fill-only, so anything already
    in the column stays — which is how a Sleep FIT capture keeps its
    per-minute-derived values without this needing to detect one. Fill-only
    also means a night Garmin later revises keeps the first value it reported;
    that is the price of never overwriting the better source, and re-deriving
    from raw is available through ``reparse`` if a correction matters.
    """

    return _project_date_payload(
        conn,
        payload,
        domain="sleep",
        table="daily_wellness",
        parser=lambda data: _without(parse_api_sleep(data), _FIT_PREFERRED_SLEEP_FIELDS),
        audit=audit,
        follow_up=_SleepStageFill(),
    )


def _without(row: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in fields}


class _SleepStageFill:
    """Fill-only second write for the columns a Sleep FIT capture owns better."""

    def __call__(self, conn: sqlite3.Connection, data: dict[str, Any]) -> bool:
        row = parse_api_sleep(data)
        stages = {
            k: v
            for k, v in row.items()
            if k == "date" or k in _FIT_PREFERRED_SLEEP_FIELDS
        }
        if not row.get("date") or all(
            stages.get(field) is None for field in _FIT_PREFERRED_SLEEP_FIELDS
        ):
            return False
        return upsert_row(
            conn,
            "daily_wellness",
            stages,
            ["date"],
            Source.API,
            replace_source=False,
        )


def _project_intraday_payload(
    conn: sqlite3.Connection,
    payload: Any,
    *,
    domain: str,
    table: str,
    value_column: str,
    extractor: Callable[[dict[str, Any]], list[tuple[str, int]]],
) -> tuple[int, bool]:
    """Project one capture-backed intraday response."""

    if _empty_api_payload(payload):
        return 0, False
    if not isinstance(payload, dict):
        raise ValueError(f"{domain} payload must be a JSON object")
    values = extractor(payload)
    changed = False
    for timestamp, value in values:
        changed = (
            upsert_row(
                conn,
                table,
                {"timestamp": timestamp, value_column: value},
                ["timestamp"],
                Source.API,
                replace_source=True,
            )
            or changed
        )
    return len(values), changed


def _project_activity_payload(
    conn: sqlite3.Connection,
    payload: Any,
    *,
    activity_id: int,
    fallback_start: Any,
    audit: list[dict],
) -> tuple[dict[str, Any], bool]:
    """Project an archived activity detail response."""

    if not isinstance(payload, dict):
        raise ValueError("activity payload must be a JSON object")
    row = parse_api_activity(payload)
    if not row.get("start_time") and isinstance(fallback_start, str):
        try:
            timestamp = datetime.fromisoformat(fallback_start.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=UTC)
            row["start_time"] = timestamp.isoformat()
        except ValueError:
            pass
    if not row.get("start_time"):
        raise ValueError("activity payload has no start_time")
    if not row.get("source_activity_id"):
        identity = normalise_identity("garmin", activity_id)
        row["source"] = identity.source
        row["source_activity_id"] = identity.source_activity_id
    changed = upsert_row(
        conn,
        "activities",
        row,
        activity_conflict_keys(row),
        Source.API,
        audit=audit,
        replace_source=True,
    )
    return row, changed


def _project_activity_capture(
    _capture: ArchiveCapture,
    *,
    conn: sqlite3.Connection,
    payload: Any,
    activity_id: int,
    fallback_start: Any,
    audit: list[dict],
) -> tuple[dict[str, Any], bool]:
    return _project_activity_payload(
        conn,
        payload,
        activity_id=activity_id,
        fallback_start=fallback_start,
        audit=audit,
    )


def _run_daily_projector(
    _capture: ArchiveCapture,
    *,
    projector: Callable[[], tuple[int, bool]],
) -> tuple[int, bool]:
    return projector()


def _start_run(conn: sqlite3.Connection, mode: str) -> int:
    cur = conn.execute(
        "INSERT INTO sync_runs (started_at, mode, status, items_synced) "
        "VALUES (?, ?, 'running', 0)",
        (datetime.now(UTC).isoformat(), mode),
    )
    assert cur.lastrowid is not None
    return int(cur.lastrowid)


def _finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    status: str,
    items: int,
    error: str | None = None,
    notes: list[dict] | None = None,
) -> None:
    conn.execute(
        "UPDATE sync_runs SET ended_at=?, status=?, items_synced=?, error=?, "
        "notes=? WHERE id=?",
        (
            datetime.now(UTC).isoformat(),
            status,
            items,
            error,
            json.dumps(notes, ensure_ascii=False) if notes else None,
            run_id,
        ),
    )


def run_daily_sync(
    *,
    db_path: Path,
    raw_dir: Path,
    api: Any,
    since: date,
    through: date,
    domains: Collection[str] | None = None,
    include_activity_components: bool = True,
) -> DailySyncResult:
    """Synchronize every domain, or one explicit durable-job subset.

    Omitting ``domains`` preserves the legacy all-in-one behavior. Durable jobs
    pass one domain at a time so a failed date/domain remains independently
    retryable without duplicating parsing or source-precedence rules.
    """

    if since > through:
        raise ValueError("since must not be after through")
    selected = _selected_domains(domains)
    api = _DomainFilteredAPI(api, selected)
    items = 0
    activity_ids: list[int] = []
    source_changed = False
    audit: list[dict] = []
    issues = _SyncIssues()
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        repository = ArchiveRepository(conn, raw_dir)

        def record_source_write(operation: Callable[[], Any]) -> Any:
            nonlocal source_changed
            before = conn.total_changes
            result = operation()
            changed = getattr(result, "changed", None)
            if changed is None:
                changed = conn.total_changes > before
            source_changed = source_changed or bool(changed)
            return result

        def project_daily_capture(
            *,
            endpoint: str,
            domain: str,
            day: date,
            payload: Any,
            projector: Callable[[], tuple[int, bool]],
        ) -> None:
            """Archive a daily response before its atomic projection."""

            nonlocal items, source_changed
            selected_domain = "wellness" if domain == "daily_wellness" else domain
            if selected_domain not in selected:
                return
            registration = capture_api_json(
                conn,
                raw_dir,
                endpoint=endpoint,
                day=day,
                payload=payload,
                domain=domain,
                source_key=f"{domain}:{day.isoformat()}",
                parser_name=domain,
                parser_version="1",
                coverage_start=day.isoformat(),
                coverage_end=day.isoformat(),
            )
            outcome = repository.project_capture(
                registration.capture,
                partial(_run_daily_projector, projector=projector),
                raise_on_error=True,
            )
            if outcome.value is None:
                raise RuntimeError(f"{domain} projection returned no result")
            projected, changed = outcome.value
            items += projected
            source_changed = source_changed or changed

        run_id = _start_run(conn, "api")
        # Persist the run marker separately so a fatal error can still update it
        # to failure instead of rolling the entire record back on context exit.
        conn.commit()
        try:
            # Activities
            for summary in api.get_activities_since(since):
                aid = summary.get("activityId")
                if aid is None:
                    continue
                summary_start = summary.get("startTimeGMT") or summary.get(
                    "startTimeLocal"
                )
                if isinstance(summary_start, str) and len(summary_start) >= 10:
                    try:
                        if date.fromisoformat(summary_start[:10]) > through:
                            continue
                    except ValueError:
                        pass
                try:
                    detail = with_backoff(
                        partial(api.get_activity_details, aid),
                        retries=3, base_delay=1.0,
                    )
                except Exception as e:
                    # Don't abort whole sync for one activity
                    issues.add("activity_detail", e, activity_id=aid)
                    continue

                # The summary provides capture coverage without inspecting the
                # newly fetched detail before its bytes are archived.
                if isinstance(summary_start, str) and len(summary_start) >= 10:
                    try:
                        day = date.fromisoformat(summary_start[:10])
                    except ValueError:
                        day = date.today()
                else:
                    day = date.today()

                try:
                    registration = capture_api_json(
                        conn,
                        raw_dir,
                        endpoint=f"activity-{aid}",
                        day=day,
                        payload=detail,
                        domain="activities",
                        source_key=f"activity:{aid}",
                        parser_name="activity",
                        parser_version="1",
                        coverage_start=day.isoformat(),
                        coverage_end=day.isoformat(),
                        metadata={"source": "garmin", "source_activity_id": str(aid)},
                    )
                    activity_outcome = repository.project_capture(
                        registration.capture,
                        partial(
                            _project_activity_capture,
                            conn=conn,
                            payload=detail,
                            activity_id=int(aid),
                            fallback_start=summary_start,
                            audit=audit,
                        ),
                        raise_on_error=True,
                    )
                    if activity_outcome.value is None:
                        raise RuntimeError("activity projection returned no result")
                    row, changed = activity_outcome.value
                    source_changed = source_changed or changed
                    items += 1
                    activity_ids.append(int(aid))
                except Exception as e:
                    # The captured bytes remain registered as failed evidence.
                    issues.add("activity", e, activity_id=aid)
                    continue

                hit = conn.execute(
                    "SELECT id FROM activities WHERE source = 'garmin' "
                    "AND source_activity_id = ?",
                    (str(aid),),
                ).fetchone()
                db_id = hit[0] if hit is not None else None

                # Records, laps, and zones have independent durable coverage.
                # A successful records fetch must never suppress a laps retry.
                try:
                    if db_id is not None and include_activity_components:
                        record_source_write(
                            partial(
                                fetch_and_store_streams,
                                conn,
                                api,
                                db_id,
                                aid,
                                raw_dir=raw_dir,
                            )
                        )
                except Exception as e:
                    source_changed = source_changed or bool(
                        getattr(e, "changed", False)
                    )
                    issues.add("activity_streams", e, activity_id=aid)

                # Cycling FTP / power-TSS recompute from the fresh power stream —
                # keeps the bike FTP derived from rides, not Garmin running power.
                try:
                    if (
                        db_id is not None
                        and include_activity_components
                        and row.get("sport") in C.CYCLE_SPORTS
                    ):
                        record_source_write(partial(recompute_one, conn, db_id))
                except Exception as e:
                    issues.add("cycling_ftp", e, activity_id=aid)

            # Per-day metrics
            for d in _day_range(since, through):
                try:
                    wellness = with_backoff(
                        partial(api.get_daily_wellness, d),
                        retries=2, base_delay=1.0,
                    )
                    project_daily_capture(
                        endpoint="daily_wellness",
                        domain="daily_wellness",
                        day=d,
                        payload=wellness,
                        projector=partial(
                            _project_date_payload,
                            conn,
                            wellness,
                            domain="daily_wellness",
                            table="daily_wellness",
                            parser=parse_daily_wellness,
                            audit=audit,
                        ),
                    )
                except Exception as e:
                    issues.add("daily_wellness", e, date=d.isoformat())

                try:
                    sleep = with_backoff(
                        partial(api.get_sleep, d),
                        retries=2,
                        base_delay=1.0,
                    )
                    project_daily_capture(
                        endpoint="sleep",
                        domain="sleep",
                        day=d,
                        payload=sleep,
                        projector=partial(
                            project_sleep_payload,
                            conn,
                            sleep,
                            audit=audit,
                        ),
                    )
                except Exception as e:
                    issues.add("sleep", e, date=d.isoformat())

                try:
                    hrv = with_backoff(
                        partial(api.get_hrv, d),
                        retries=2,
                        base_delay=1.0,
                    )
                    project_daily_capture(
                        endpoint="hrv",
                        domain="hrv",
                        day=d,
                        payload=hrv,
                        projector=partial(
                            _project_date_payload,
                            conn,
                            hrv,
                            domain="hrv",
                            table="hrv_nightly",
                            parser=parse_hrv_nightly,
                            audit=audit,
                        ),
                    )
                except Exception as e:
                    issues.add("hrv", e, date=d.isoformat())

                try:
                    ts = with_backoff(
                        partial(api.get_training_status, d),
                        retries=2, base_delay=1.0,
                    )
                    project_daily_capture(
                        endpoint="training_status",
                        domain="training_status",
                        day=d,
                        payload=ts,
                        projector=partial(
                            _project_date_payload,
                            conn,
                            ts,
                            domain="training_status",
                            table="training_status_daily",
                            parser=parse_training_status,
                            no_data_predicate=is_empty_training_status_row,
                            audit=audit,
                        ),
                    )
                except Exception as e:
                    issues.add("training_status", e, date=d.isoformat())

                try:
                    hr_payload = with_backoff(
                        partial(api.get_intraday_hr, d),
                        retries=2, base_delay=1.0,
                    )
                    project_daily_capture(
                        endpoint="intraday_hr",
                        domain="intraday_hr",
                        day=d,
                        payload=hr_payload,
                        projector=partial(
                            _project_intraday_payload,
                            conn,
                            hr_payload,
                            domain="intraday_hr",
                            table="intraday_hr",
                            value_column="hr",
                            extractor=extract_hr_values,
                        ),
                    )
                except Exception as e:
                    issues.add("intraday_hr", e, date=d.isoformat())

                try:
                    stress_payload = with_backoff(
                        partial(api.get_intraday_stress, d),
                        retries=2, base_delay=1.0,
                    )
                    project_daily_capture(
                        endpoint="intraday_stress",
                        domain="intraday_stress",
                        day=d,
                        payload=stress_payload,
                        projector=partial(
                            _project_intraday_payload,
                            conn,
                            stress_payload,
                            domain="intraday_stress",
                            table="intraday_stress",
                            value_column="stress_score",
                            extractor=extract_stress_values,
                        ),
                    )
                except Exception as e:
                    issues.add("intraday_stress", e, date=d.isoformat())

                try:
                    spo2_payload = with_backoff(
                        partial(api.get_intraday_spo2, d),
                        retries=2, base_delay=1.0,
                    )
                    project_daily_capture(
                        endpoint="intraday_spo2",
                        domain="intraday_spo2",
                        day=d,
                        payload=spo2_payload,
                        projector=partial(
                            _project_intraday_payload,
                            conn,
                            spo2_payload,
                            domain="intraday_spo2",
                            table="intraday_spo2",
                            value_column="spo2_pct",
                            extractor=extract_spo2_values,
                        ),
                    )
                except Exception as e:
                    issues.add("intraday_spo2", e, date=d.isoformat())

            # Lactate threshold (Garmin's own LT-speed history + latest LTHR/FTP)
            if "lactate_threshold" in selected:
                try:
                    items += record_source_write(
                        lambda: with_backoff(
                            lambda: sync_lactate_threshold(
                                conn,
                                api,
                                raw_dir=raw_dir,
                                since=since,
                                through=through,
                            ),
                            retries=2,
                            base_delay=1.0,
                        )
                    )
                except Exception as e:
                    issues.add("lactate_threshold", e)

            # PRs / badges
            if "personal_records" in selected:
                try:
                    personal_records = with_backoff(
                        api.get_personal_records,
                        retries=2,
                        base_delay=1.0,
                    )
                    registration = capture_api_json(
                        conn,
                        raw_dir,
                        endpoint=f"personal-records-{through.isoformat()}",
                        day=through,
                        payload=personal_records,
                        domain="personal_records",
                        source_key=f"snapshot:{through.isoformat()}",
                        parser_name="personal_records",
                        parser_version="1",
                        coverage_start=since.isoformat(),
                        coverage_end=through.isoformat(),
                    )
                    outcome = ArchiveRepository(conn, raw_dir).project_capture(
                        registration.capture,
                        lambda _capture: project_personal_records_payload(
                            conn,
                            personal_records,
                            naive_tz=datetime.now().astimezone().tzinfo or UTC,
                        ),
                        raise_on_error=True,
                    )
                    items += int(outcome.value or 0)
                except Exception as e:
                    issues.add("personal_records", e)

            if "badges" in selected:
                try:
                    badges = with_backoff(
                        api.get_badges,
                        retries=2,
                        base_delay=1.0,
                    )
                    registration = capture_api_json(
                        conn,
                        raw_dir,
                        endpoint=f"badges-{through.isoformat()}",
                        day=through,
                        payload=badges,
                        domain="badges",
                        source_key=f"snapshot:{through.isoformat()}",
                        parser_name="badges",
                        parser_version="1",
                        coverage_start=since.isoformat(),
                        coverage_end=through.isoformat(),
                    )
                    outcome = ArchiveRepository(conn, raw_dir).project_capture(
                        registration.capture,
                        lambda _capture: project_badges_payload(conn, badges),
                        raise_on_error=True,
                    )
                    items += int(outcome.value or 0)
                except Exception as e:
                    issues.add("badges", e)

            status = "partial" if issues.total else "success"
            notes = [
                {"type": "source_change", "changed": source_changed},
                *audit,
                *issues.notes(),
            ]
            _finish_run(
                conn,
                run_id,
                status,
                items,
                error=issues.summary(),
                notes=notes or None,
            )
            conn.commit()
            return DailySyncResult(
                items,
                changed=source_changed,
                status=status,
                error=issues.summary(),
                activity_ids=activity_ids,
            )
        except Exception as e:
            notes = [
                {"type": "source_change", "changed": source_changed},
                *audit,
                *issues.notes(),
            ]
            _finish_run(
                conn,
                run_id,
                "failure",
                items,
                error=str(e)[:2000],
                notes=notes or None,
            )
            conn.commit()
            raise
