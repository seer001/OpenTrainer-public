"""Fail-closed replay of Archive v2 into a newly created SQLite database."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from typing import Any

from opentrainer.analysis.rebuild import RebuildReport, run_rebuild
from opentrainer.archive.repository import ArchiveCapture, ArchiveRepository
from opentrainer.archive.verify import ArchiveVerification, verify_archive
from opentrainer.config import AthleteConfig, Config
from opentrainer.db.migrate import (
    apply_migrations,
    current_version,
    require_current_schema,
    required_schema_version,
)
from opentrainer.parsers.activity import (
    ACTIVITY_STREAMS_PARSER_VERSION,
    parse_api_activity,
    parse_api_laps,
    parse_api_streams,
    parse_api_zones,
)
from opentrainer.parsers.hrv import parse_hrv_nightly
from opentrainer.parsers.training_status import (
    is_empty_training_status_row,
    parse_training_status,
)
from opentrainer.parsers.wellness import parse_daily_wellness
from opentrainer.sources.garmin_api import (
    extract_hr_values,
    extract_spo2_values,
    extract_stress_values,
)
from opentrainer.sync.upsert import Source, upsert_row

SEED_FORMAT = "opentrainer.legacy_db_seed.v1"

# Business projections only.  Archive/job/analysis infrastructure is either
# copied separately or reconstructed at the target schema head.
_SEED_TABLES = (
    "activity_types",
    "tags",
    "equipment_categories",
    "training_goals",
    "activities",
    "daily_wellness",
    "hrv_nightly",
    "training_status_daily",
    "intraday_hr",
    "intraday_stress",
    "intraday_spo2",
    "sleep_segments",
    "badges",
    "weight_log",
    "daily_notes",
    "health_events",
    "app_preferences",
    "saved_views",
    "dashboard_layouts",
    "equipment_category_sports",
    "equipment_items",
    "equipment_defaults",
    "training_plans",
    "plan_phases",
    "plan_workouts",
    "activity_records",
    "activity_laps",
    "activity_splits_auto",
    "activity_zones",
    "activity_best_efforts",
    "strength_sets",
    "swim_lengths",
    "activity_rr",
    "activity_data_coverage",
    "activity_annotations",
    "activity_tags",
    "activity_equipment",
    "personal_records",
    "races",
    "lt_estimates",
    "plan_adherence",
)

_LOCAL_PROJECTION_TABLES = frozenset(
    {
        "activity_types",
        "activities",
        "tags",
        "equipment_categories",
        "training_goals",
        "daily_notes",
        "health_events",
        "app_preferences",
        "saved_views",
        "dashboard_layouts",
        "equipment_category_sports",
        "equipment_items",
        "equipment_defaults",
        "training_plans",
        "plan_phases",
        "plan_workouts",
        "activity_annotations",
        "activity_tags",
        "activity_equipment",
        "weight_log",
        "athlete_profile",
        "races",
        "plan_adherence",
    }
)

_NATURAL_KEYS: dict[str, tuple[str, ...]] = {
    "activities": ("source", "source_activity_id", "start_time", "sport"),
    "daily_wellness": ("date",),
    "hrv_nightly": ("date",),
    "training_status_daily": ("date",),
    "intraday_hr": ("timestamp",),
    "intraday_stress": ("timestamp",),
    "intraday_spo2": ("timestamp",),
    "sleep_segments": ("start_time",),
    "activity_records": ("activity_id", "timestamp"),
    "activity_laps": ("activity_id", "lap_index"),
    "activity_zones": ("activity_id", "zone_type", "zone_index"),
    "activity_data_coverage": ("activity_id", "domain"),
    "activity_rr": ("activity_id", "seq"),
    "local_events": ("event_key",),
    "app_preferences": ("key",),
    "daily_notes": ("date",),
    "saved_views": ("view_type", "name"),
}

_TABLE_DOMAINS = {
    "activities": "activities",
    "activity_records": "records",
    "activity_laps": "laps",
    "activity_zones": "zones",
    "activity_data_coverage": "coverage",
    "activity_rr": "rr",
    "daily_wellness": "wellness",
    "hrv_nightly": "hrv",
    "training_status_daily": "training_status",
    "intraday_hr": "intraday_hr",
    "intraday_stress": "intraday_stress",
    "intraday_spo2": "intraday_spo2",
    "sleep_segments": "sleep",
    "personal_records": "personal_records",
    "badges": "badges",
}

Projector = Callable[[sqlite3.Connection, ArchiveCapture], None]


class ReplayBlocked(RuntimeError):
    """Raised on request when a replay report contains blocked domains."""

    def __init__(self, report: ReplayReport) -> None:
        self.report = report
        super().__init__(
            "archive replay blocked: " + ", ".join(report.blocked_domains)
        )


@dataclass(frozen=True)
class TableComparison:
    table: str
    source_count: int
    target_count: int
    source_hash: str
    target_hash: str
    content_match: bool
    natural_keys_match: bool | None


@dataclass(frozen=True)
class AggregateComparison:
    name: str
    source: int | float | str | None
    target: int | float | str | None
    matched: bool


@dataclass(frozen=True)
class ReplayReport:
    success: bool
    target_db: Path
    schema_version: int
    seed_capture_id: int | None
    captures_replayed: int
    local_events_replayed: int
    analysis_rebuilt: bool
    blocked_domains: tuple[str, ...]
    table_comparisons: tuple[TableComparison, ...]
    aggregate_comparisons: tuple[AggregateComparison, ...]
    source_coverage: dict[str, dict[str, int]]
    target_coverage: dict[str, dict[str, int]]
    analysis_report: RebuildReport | None
    archive_verification: ArchiveVerification

    def as_json_data(self) -> dict[str, Any]:
        data = asdict(self)
        data["target_db"] = str(self.target_db)
        return data


class ProjectionRegistry:
    """Extensible domain-to-projector registry used by replay."""

    def __init__(self) -> None:
        self._projectors: dict[str, Projector] = {}

    def register(self, domain: str, projector: Projector) -> None:
        name = domain.strip()
        if not name:
            raise ValueError("projection domain must not be empty")
        self._projectors[name] = projector

    def resolve(self, domain: str) -> Projector | None:
        return self._projectors.get(domain)

    def copy(self) -> ProjectionRegistry:
        clone = ProjectionRegistry()
        clone._projectors.update(self._projectors)
        return clone


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        is not None
    )


def _table_columns(conn: sqlite3.Connection, table: str) -> tuple[str, ...]:
    return tuple(str(row[1]) for row in conn.execute(f'PRAGMA table_info("{table}")'))


def _canonical(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"$bytes": value.hex()}
    return value


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        default=_canonical,
    )


def _rows_as_dicts(
    conn: sqlite3.Connection,
    table: str,
    *,
    exclude_columns: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    columns = _table_columns(conn, table)
    rows = conn.execute(f'SELECT * FROM "{table}"').fetchall()
    result = [
        {
            column: _canonical(value)
            for column, value in zip(columns, row, strict=True)
            if column not in exclude_columns
        }
        for row in rows
    ]
    result.sort(key=_canonical_json)
    return result


def _rows_hash(rows: list[dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        digest.update(_canonical_json(row).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _natural_key_set(
    rows: list[dict[str, Any]],
    columns: tuple[str, ...],
) -> set[str]:
    return {
        _canonical_json([row.get(column) for column in columns])
        for row in rows
    }


def _seed_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    tables: dict[str, list[dict[str, Any]]] = {}
    for table in _SEED_TABLES:
        if _table_exists(conn, table):
            tables[table] = _rows_as_dicts(conn, table)
    capture_row = conn.execute(
        "SELECT COALESCE(MAX(id), 0) FROM archive_captures"
    ).fetchone()
    event_row = conn.execute("SELECT COALESCE(MAX(id), 0) FROM local_events").fetchone()
    schema_row = conn.execute(
        "SELECT COALESCE(MAX(version), 0) FROM schema_version"
    ).fetchone()
    assert capture_row is not None and event_row is not None and schema_row is not None
    return {
        "format": SEED_FORMAT,
        "schema_version": int(schema_row[0]),
        "captured_through_capture_id": int(capture_row[0]),
        "captured_through_local_event_id": int(event_row[0]),
        "tables": tables,
    }


def capture_legacy_db_seed(
    db_path: Path,
    raw_root: Path,
    *,
    captured_at: str | None = None,
) -> ArchiveCapture:
    """Capture a canonical projection snapshot for legacy rows without raw data."""

    schema = require_current_schema(db_path)
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        payload = _seed_payload(conn)
        repository = ArchiveRepository(conn, raw_root)
        capture = repository.capture_json(
            payload,
            domain="legacy_db_seed",
            source="local_database",
            source_key=(
                f"schema:{schema}:capture:{payload['captured_through_capture_id']}:"
                f"event:{payload['captured_through_local_event_id']}"
            ),
            captured_at=captured_at,
            parser_name="legacy_db_seed",
            parser_version="1",
            coverage_provenance="legacy_db_seed",
            metadata={
                "table_count": len(payload["tables"]),
                "captured_through_capture_id": payload["captured_through_capture_id"],
                "captured_through_local_event_id": payload[
                    "captured_through_local_event_id"
                ],
            },
        )
        capture = repository.mark_parsed(capture.id)
        conn.commit()
        return capture


def _load_json_capture(capture: ArchiveCapture) -> Any:
    try:
        return json.loads(capture.path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"capture {capture.id} is not valid UTF-8 JSON") from exc


def _project_activity(conn: sqlite3.Connection, capture: ArchiveCapture) -> None:
    payload = _load_json_capture(capture)
    if not isinstance(payload, dict):
        raise ValueError("activity payload must be a JSON object")
    row = parse_api_activity(payload)
    if not row.get("source_activity_id") or not row.get("start_time") or not row.get("sport"):
        raise ValueError("activity payload is missing its natural key")
    upsert_row(
        conn,
        "activities",
        row,
        ["source", "source_activity_id"],
        Source.API,
        replace_source=True,
    )


def _project_sleep(conn: sqlite3.Connection, capture: ArchiveCapture) -> None:
    from opentrainer.sync.daily import project_sleep_payload

    payload = _load_json_capture(capture)
    if payload is None or payload == {}:
        return
    project_sleep_payload(conn, payload)


def _project_daily(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
    *,
    table: str,
    parser: Callable[[dict[str, Any]], dict[str, Any]],
    no_data_predicate: Callable[[dict[str, Any]], bool] | None = None,
) -> None:
    payload = _load_json_capture(capture)
    if payload is None or payload == {}:
        return
    if not isinstance(payload, dict):
        raise ValueError(f"{capture.domain} payload must be a JSON object")
    row = parser(payload)
    if no_data_predicate is not None and no_data_predicate(row):
        return
    if not row.get("date"):
        raise ValueError(f"{capture.domain} payload is missing date")
    upsert_row(conn, table, row, ["date"], Source.API, replace_source=True)


def _project_intraday(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
    *,
    table: str,
    value_column: str,
    extractor: Callable[[Any], list[tuple[str, int]]],
) -> None:
    payload = _load_json_capture(capture)
    if payload is None or payload == {}:
        return
    if not isinstance(payload, dict):
        raise ValueError(f"{capture.domain} payload must be a JSON object")
    values = extractor(payload)
    for timestamp, value in values:
        conn.execute(
            f'INSERT INTO "{table}" (timestamp, "{value_column}") VALUES (?, ?) '
            f'ON CONFLICT(timestamp) DO UPDATE SET "{value_column}" = excluded."{value_column}"',
            (timestamp, value),
        )


def _project_zones(conn: sqlite3.Connection, capture: ArchiveCapture) -> None:
    payload = _load_json_capture(capture)
    activity_id = _activity_id_for_capture(conn, capture)
    zones = parse_api_zones(payload or [])
    from opentrainer.sync.backfill_streams import _set_coverage  # noqa: PLC0415
    from opentrainer.sync.streams import write_activity_zones  # noqa: PLC0415

    result = write_activity_zones(conn, activity_id, zones, commit=False)
    if not capture.source_key.startswith("activity:"):
        # Legacy hr-zones captures predate the durable coverage table.  Replay
        # their historical projection exactly; new capture-first writes always
        # use the activity:<id> key and carry explicit coverage provenance.
        return
    _set_coverage(
        conn,
        activity_id,
        "zones",
        "complete" if result else "not_provided",
        item_count=int(result),
        archive_capture_id=capture.id,
        parser_version=capture.parser_version or "1",
        commit=False,
    )


def _activity_id_for_capture(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
) -> int:
    match = re.search(
        r"(?:hr-zones-|activity-streams-|activity-typed-splits-|"
        r"activity-zones-|activity:)(\d+)",
        capture.source_key,
    )
    if match is None:
        raise ValueError(
            f"{capture.domain} capture source key does not identify a Garmin activity"
        )
    hit = conn.execute(
        "SELECT id FROM activities WHERE source = 'garmin' AND source_activity_id = ?",
        (match.group(1),),
    ).fetchone()
    if hit is None:
        raise ValueError(
            f"{capture.domain} capture references an activity not yet replayed"
        )
    return int(hit[0])


def _project_activity_streams(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
) -> None:
    payload = _load_json_capture(capture)
    activity_id = _activity_id_for_capture(conn, capture)
    from opentrainer.sync.backfill_streams import (  # noqa: PLC0415
        _set_coverage,
        apply_stream_summary,
    )
    from opentrainer.sync.streams import write_activity_records  # noqa: PLC0415

    activity_row = conn.execute(
        "SELECT sport FROM activities WHERE id = ?",
        (activity_id,),
    ).fetchone()
    activity_sport = (
        str(activity_row[0])
        if activity_row is not None and activity_row[0] is not None
        else None
    )
    apply_stream_summary(conn, activity_id, payload)
    records = list(parse_api_streams(payload, sport=activity_sport))
    result = write_activity_records(conn, activity_id, records, commit=False)
    _set_coverage(
        conn,
        activity_id,
        "records",
        "complete" if result else "partial",
        item_count=int(result),
        archive_capture_id=capture.id,
        parser_version=ACTIVITY_STREAMS_PARSER_VERSION,
        commit=False,
    )


def _project_activity_laps(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
) -> None:
    payload = _load_json_capture(capture)
    activity_id = _activity_id_for_capture(conn, capture)
    from opentrainer.sync.backfill_streams import _set_coverage  # noqa: PLC0415
    from opentrainer.sync.streams import write_activity_laps  # noqa: PLC0415

    laps = [
        {
            **lap,
            "source": "garmin_api",
            "archive_capture_id": capture.id,
        }
        for lap in parse_api_laps(payload)
    ]
    result = write_activity_laps(conn, activity_id, laps, commit=False)
    _set_coverage(
        conn,
        activity_id,
        "laps",
        "complete" if result else "not_provided",
        item_count=int(result),
        archive_capture_id=capture.id,
        parser_version=capture.parser_version or "1",
        commit=False,
    )


def _project_lactate_threshold_range(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
) -> None:
    from opentrainer.sync.lactate_threshold import (  # noqa: PLC0415
        project_lactate_threshold_range_payload,
    )

    project_lactate_threshold_range_payload(conn, _load_json_capture(capture))


def _project_lactate_threshold_latest(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
) -> None:
    from opentrainer.sync.lactate_threshold import (  # noqa: PLC0415
        project_lactate_threshold_latest_payload,
    )

    project_lactate_threshold_latest_payload(conn, _load_json_capture(capture))


def _project_personal_records(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
) -> None:
    from opentrainer.sync.daily import project_personal_records_payload  # noqa: PLC0415

    project_personal_records_payload(
        conn,
        _load_json_capture(capture),
        naive_tz=datetime.now().astimezone().tzinfo or UTC,
    )


def _project_badges(conn: sqlite3.Connection, capture: ArchiveCapture) -> None:
    from opentrainer.sync.daily import project_badges_payload  # noqa: PLC0415

    project_badges_payload(conn, _load_json_capture(capture))


def _project_original_fit(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
) -> None:
    from opentrainer.sync.rr_import import (  # noqa: PLC0415
        project_original_fit_capture,
    )

    project_original_fit_capture(conn, capture)


def _project_fit(conn: sqlite3.Connection, capture: ArchiveCapture) -> None:
    # Import lazily so the archive core does not create an import cycle for the
    # normal sync path.
    from opentrainer.sync.fit_import import (  # noqa: PLC0415
        _import_activity,
        _import_monitor,
        _import_sleep,
    )

    if capture.domain == "fit_activity":
        _import_activity(
            conn,
            capture.path,
            source=(
                "manual_fit"
                if capture.source == "manual_upload"
                else capture.source
            ),
            archive_capture_id=capture.id,
        )
    elif capture.domain == "fit_monitor":
        _import_monitor(conn, capture.path)
    elif capture.domain == "fit_sleep":
        _import_sleep(conn, capture.path)
    else:
        raise ValueError("generic FIT capture has no recorded parser owner")


def _project_manual_xml(
    conn: sqlite3.Connection,
    capture: ArchiveCapture,
) -> None:
    """Replay a manual GPX/TCX through the same fill-only projection contract."""

    # Import lazily so normal archive verification does not pull in API
    # services or create an archive/import module cycle.
    from opentrainer.api.services.imports import (  # noqa: PLC0415
        _parse_archived_upload,
        _project_upload,
    )

    file_format = {
        "gpx_activity": "gpx",
        "tcx_activity": "tcx",
    }.get(capture.domain)
    if file_format is None:
        raise ValueError(f"unsupported manual XML domain: {capture.domain}")
    parsed = _parse_archived_upload(file_format, capture)
    _project_upload(conn, file_format, capture, parsed)


def default_projection_registry() -> ProjectionRegistry:
    registry = ProjectionRegistry()
    registry.register("activities", _project_activity)
    registry.register(
        "daily_wellness",
        lambda conn, capture: _project_daily(
            conn,
            capture,
            table="daily_wellness",
            parser=parse_daily_wellness,
        ),
    )
    # Sleep goes through the sync's own projection rather than the generic
    # daily one: stage and duration totals are written fill-only there so a
    # Sleep FIT capture keeps its finer values, and a replay that used the
    # generic path would overwrite them and then fail its own fidelity check.
    registry.register("sleep", _project_sleep)
    registry.register(
        "hrv",
        lambda conn, capture: _project_daily(
            conn,
            capture,
            table="hrv_nightly",
            parser=parse_hrv_nightly,
        ),
    )
    registry.register(
        "training_status",
        lambda conn, capture: _project_daily(
            conn,
            capture,
            table="training_status_daily",
            parser=parse_training_status,
            no_data_predicate=is_empty_training_status_row,
        ),
    )
    registry.register(
        "intraday_hr",
        lambda conn, capture: _project_intraday(
            conn,
            capture,
            table="intraday_hr",
            value_column="hr",
            extractor=extract_hr_values,
        ),
    )
    registry.register(
        "intraday_stress",
        lambda conn, capture: _project_intraday(
            conn,
            capture,
            table="intraday_stress",
            value_column="stress_score",
            extractor=extract_stress_values,
        ),
    )
    registry.register(
        "intraday_spo2",
        lambda conn, capture: _project_intraday(
            conn,
            capture,
            table="intraday_spo2",
            value_column="spo2_pct",
            extractor=extract_spo2_values,
        ),
    )
    registry.register("activity_streams", _project_activity_streams)
    registry.register("activity_laps", _project_activity_laps)
    registry.register("activity_zones", _project_zones)
    registry.register("lactate_threshold_range", _project_lactate_threshold_range)
    registry.register("lactate_threshold_latest", _project_lactate_threshold_latest)
    registry.register("personal_records", _project_personal_records)
    registry.register("badges", _project_badges)
    registry.register("activity_original_fit", _project_original_fit)
    for domain in ("fit_activity", "fit_monitor", "fit_sleep", "fit"):
        registry.register(domain, _project_fit)
    registry.register("gpx_activity", _project_manual_xml)
    registry.register("tcx_activity", _project_manual_xml)
    return registry


def _copy_archive_ledger(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
) -> None:
    blob_columns = _table_columns(source, "archive_blobs")
    capture_columns = _table_columns(source, "archive_captures")
    event_columns = _table_columns(source, "local_events")
    for table, columns in (
        ("archive_blobs", blob_columns),
        ("archive_captures", capture_columns),
        ("local_events", event_columns),
    ):
        marks = ", ".join("?" for _ in columns)
        names = ", ".join(f'"{column}"' for column in columns)
        if table == "archive_blobs":
            rows = source.execute(
                f'SELECT {names} FROM "{table}" ORDER BY sha256'
            ).fetchall()
        else:
            rows = source.execute(
                f'SELECT {names} FROM "{table}" ORDER BY id'
            ).fetchall()
        target.executemany(
            f'INSERT OR IGNORE INTO "{table}" ({names}) VALUES ({marks})',
            rows,
        )


def _latest_seed(
    source: sqlite3.Connection,
    raw_root: Path,
) -> tuple[ArchiveCapture, dict[str, Any]] | None:
    row = source.execute(
        """
        SELECT id FROM archive_captures
        WHERE domain = 'legacy_db_seed'
          AND coverage_provenance = 'legacy_db_seed'
        ORDER BY id DESC LIMIT 1
        """
    ).fetchone()
    if row is None:
        return None
    capture = ArchiveRepository(source, raw_root).get_capture(int(row[0]))
    payload = _load_json_capture(capture)
    if not isinstance(payload, dict) or payload.get("format") != SEED_FORMAT:
        raise ValueError("latest legacy_db_seed capture has an unsupported format")
    if not isinstance(payload.get("tables"), dict):
        raise ValueError("latest legacy_db_seed capture has no table map")
    return capture, payload


def _apply_seed(target: sqlite3.Connection, payload: Mapping[str, Any]) -> None:
    tables = payload.get("tables")
    if not isinstance(tables, dict):
        raise ValueError("legacy seed tables must be an object")
    unknown = sorted(set(tables) - set(_SEED_TABLES))
    if unknown:
        raise ValueError("legacy seed contains unsupported tables: " + ", ".join(unknown))
    for table in _SEED_TABLES:
        rows = tables.get(table, [])
        if not isinstance(rows, list):
            raise ValueError(f"legacy seed table {table} is not a row list")
        allowed_columns = set(_table_columns(target, table))
        for row in rows:
            if not isinstance(row, dict) or not row:
                raise ValueError(f"legacy seed table {table} contains an invalid row")
            columns = tuple(str(column) for column in row)
            if not set(columns) <= allowed_columns:
                raise ValueError(f"legacy seed table {table} contains unknown columns")
            values = tuple(row[column] for column in columns)
            names = ", ".join(f'"{column}"' for column in columns)
            marks = ", ".join("?" for _ in columns)
            target.execute(
                f'INSERT OR REPLACE INTO "{table}" ({names}) VALUES ({marks})',
                values,
            )


def _project_local_event(conn: sqlite3.Connection, row: tuple[Any, ...]) -> None:
    event_id, event_type, payload_json = int(row[0]), str(row[1]), str(row[2])
    try:
        payload = json.loads(payload_json)
    except json.JSONDecodeError as exc:
        raise ValueError(f"local event {event_id} payload is invalid JSON") from exc
    projection = payload.get("projection") if isinstance(payload, dict) else None
    if not isinstance(projection, dict):
        raise ValueError(
            f"local event {event_id} ({event_type}) has no replay projection envelope"
        )
    table = str(projection.get("table", ""))
    operation = str(projection.get("operation", "upsert"))
    key = projection.get("key")
    values = projection.get("values", {})
    if (
        table not in _LOCAL_PROJECTION_TABLES
        or not isinstance(key, dict)
        or not key
        or not isinstance(values, dict)
    ):
        raise ValueError(f"local event {event_id} has an unsafe projection envelope")
    allowed = set(_table_columns(conn, table))
    if not set(key) <= allowed or not set(values) <= allowed:
        raise ValueError(f"local event {event_id} projection uses unknown columns")
    where = " AND ".join(f'"{column}" = ?' for column in key)
    if operation == "delete":
        conn.execute(
            f'DELETE FROM "{table}" WHERE {where}',
            tuple(key.values()),
        )
        return
    if operation == "update":
        if not values:
            return
        assignments = ", ".join(f'"{column}" = ?' for column in values)
        cursor = conn.execute(
            f'UPDATE "{table}" SET {assignments} WHERE {where}',
            (*values.values(), *key.values()),
        )
        if cursor.rowcount != 1:
            raise ValueError(
                f"local event {event_id} update projection matched "
                f"{cursor.rowcount} rows"
            )
        return
    if operation != "upsert":
        raise ValueError(f"local event {event_id} uses unsupported operation {operation}")
    complete = {**key, **values}
    columns = tuple(complete)
    names = ", ".join(f'"{column}"' for column in columns)
    marks = ", ".join("?" for _ in columns)
    updates = [column for column in columns if column not in key]
    if updates:
        conflict = ", ".join(f'"{column}"' for column in key)
        update_sql = ", ".join(
            f'"{column}" = excluded."{column}"' for column in updates
        )
        sql = (
            f'INSERT INTO "{table}" ({names}) VALUES ({marks}) '
            f"ON CONFLICT ({conflict}) DO UPDATE SET {update_sql}"
        )
    else:
        sql = f'INSERT OR IGNORE INTO "{table}" ({names}) VALUES ({marks})'
    conn.execute(sql, tuple(complete.values()))


def _coverage(conn: sqlite3.Connection) -> dict[str, dict[str, int]]:
    result: defaultdict[str, Counter[str]] = defaultdict(Counter)
    if not _table_exists(conn, "activity_data_coverage"):
        return {}
    for domain, state, count in conn.execute(
        "SELECT domain, state, COUNT(*) FROM activity_data_coverage "
        "GROUP BY domain, state ORDER BY domain, state"
    ):
        result[str(domain)][str(state)] = int(count)
    return {domain: dict(states) for domain, states in sorted(result.items())}


def _compare_tables(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
) -> tuple[TableComparison, ...]:
    comparisons: list[TableComparison] = []
    for table in _SEED_TABLES:
        # Coverage check timestamps describe when each projection ran, not its
        # reconstructed business state. Replays must match state/source/parser/
        # count/provenance while remaining free to run at a later wall-clock time.
        excluded = (
            frozenset({"checked_at", "last_success_at"})
            if table == "activity_data_coverage"
            else frozenset()
        )
        source_rows = _rows_as_dicts(
            source,
            table,
            exclude_columns=excluded,
        )
        target_rows = _rows_as_dicts(
            target,
            table,
            exclude_columns=excluded,
        )
        key_columns = _NATURAL_KEYS.get(table)
        natural_match = (
            _natural_key_set(source_rows, key_columns)
            == _natural_key_set(target_rows, key_columns)
            if key_columns is not None
            else None
        )
        source_hash = _rows_hash(source_rows)
        target_hash = _rows_hash(target_rows)
        comparisons.append(
            TableComparison(
                table=table,
                source_count=len(source_rows),
                target_count=len(target_rows),
                source_hash=source_hash,
                target_hash=target_hash,
                content_match=source_hash == target_hash,
                natural_keys_match=natural_match,
            )
        )
    return tuple(comparisons)


def _scalar(conn: sqlite3.Connection, sql: str) -> int | float | str | None:
    row = conn.execute(sql).fetchone()
    if row is None or row[0] is None:
        return None
    value = row[0]
    if isinstance(value, float):
        return round(value, 8)
    if isinstance(value, (int, str)):
        return value
    return str(value)


def _compare_aggregates(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
) -> tuple[AggregateComparison, ...]:
    queries = {
        "activities.count": "SELECT COUNT(*) FROM activities",
        "activities.distance_m": "SELECT ROUND(COALESCE(SUM(distance_m), 0), 8) FROM activities",
        "activities.duration_s": "SELECT ROUND(COALESCE(SUM(duration_s), 0), 8) FROM activities",
        "records.count": "SELECT COUNT(*) FROM activity_records",
        "laps.count": "SELECT COUNT(*) FROM activity_laps",
        "wellness.count": "SELECT COUNT(*) FROM daily_wellness",
        "local_state.count": (
            "SELECT "
            "(SELECT COUNT(*) FROM activity_annotations) + "
            "(SELECT COUNT(*) FROM daily_notes) + "
            "(SELECT COUNT(*) FROM health_events) + "
            "(SELECT COUNT(*) FROM training_plans)"
        ),
    }
    comparisons = []
    for name, sql in queries.items():
        source_value = _scalar(source, sql)
        target_value = _scalar(target, sql)
        comparisons.append(
            AggregateComparison(
                name=name,
                source=source_value,
                target=target_value,
                matched=source_value == target_value,
            )
        )
    return tuple(comparisons)


def _replay_config(
    target_db: Path,
    raw_root: Path,
    source_config: Config | None,
) -> Config:
    if source_config is not None:
        return replace(
            source_config,
            db_path=target_db,
            data_dir=target_db.parent,
            raw_dir=raw_root,
            log_dir=target_db.parent / "logs",
        )
    return Config(
        config_path=target_db.parent / "archive-replay.toml",
        data_dir=target_db.parent,
        db_path=target_db,
        raw_dir=raw_root,
        log_dir=target_db.parent / "logs",
        garmin_email="",
        backfill_since=date(1970, 1, 1),
        daily_overlap_days=0,
        fit_mount_candidates=[],
        athlete=AthleteConfig(),
    )


def _empty_report(
    *,
    target_db: Path,
    verification: ArchiveVerification,
    blocked: tuple[str, ...],
) -> ReplayReport:
    return ReplayReport(
        success=False,
        target_db=target_db,
        schema_version=0,
        seed_capture_id=None,
        captures_replayed=0,
        local_events_replayed=0,
        analysis_rebuilt=False,
        blocked_domains=blocked,
        table_comparisons=(),
        aggregate_comparisons=(),
        source_coverage={},
        target_coverage={},
        analysis_report=None,
        archive_verification=verification,
    )


def replay_archive(
    source_db: Path,
    raw_root: Path,
    target_db: Path,
    *,
    source_config: Config | None = None,
    registry: ProjectionRegistry | None = None,
    as_of: date | None = None,
    raise_on_blocked: bool = False,
) -> ReplayReport:
    """Rebuild an empty target and prove it matches source projections.

    The function never overwrites a populated target.  Unsupported captures,
    local events without a projection envelope, integrity failures, table
    mismatches, and analysis rebuild failures all produce a blocked report.
    """

    require_current_schema(source_db)
    resolved_source = source_db.resolve()
    resolved_raw_root = raw_root.resolve()
    resolved_target = target_db.resolve(strict=False)
    if target_db.is_symlink():
        raise ValueError(f"replay target must not be a symbolic link: {target_db}")
    if resolved_target == resolved_source:
        raise ValueError("replay target must differ from the source database")
    if (
        resolved_target == resolved_raw_root
        or resolved_raw_root in resolved_target.parents
    ):
        raise ValueError("replay target must not be inside the raw archive")

    verification = verify_archive(source_db, raw_root)
    if not verification.valid:
        report = _empty_report(
            target_db=target_db,
            verification=verification,
            blocked=("archive_integrity",),
        )
        if raise_on_blocked:
            raise ReplayBlocked(report)
        return report
    if target_db.exists() and (target_db.stat().st_size > 0 or current_version(target_db) > 0):
        raise FileExistsError(f"replay target must be empty: {target_db}")

    apply_migrations(target_db)
    blocked: set[str] = set()
    captures_replayed = 0
    events_replayed = 0
    seed_capture_id: int | None = None
    seed_capture_threshold = 0
    seed_event_threshold = 0
    active_registry = registry.copy() if registry is not None else default_projection_registry()

    with (
        closing(sqlite3.connect(source_db)) as source, source,
        closing(sqlite3.connect(target_db)) as target, target,
    ):
        source.execute("PRAGMA foreign_keys = ON")
        target.execute("PRAGMA foreign_keys = ON")
        _copy_archive_ledger(source, target)
        try:
            seed = _latest_seed(source, raw_root)
            if seed is not None:
                seed_capture, seed_payload = seed
                seed_capture_id = seed_capture.id
                seed_capture_threshold = int(
                    seed_payload.get("captured_through_capture_id", 0)
                )
                seed_event_threshold = int(
                    seed_payload.get("captured_through_local_event_id", 0)
                )
                _apply_seed(target, seed_payload)
        except (OSError, ValueError, sqlite3.Error) as exc:
            blocked.add(f"legacy_db_seed:{type(exc).__name__}")

        repository = ArchiveRepository(target, raw_root)
        capture_rows = source.execute(
            """
            SELECT id, domain FROM archive_captures
            WHERE domain <> 'legacy_db_seed' AND id > ?
            ORDER BY captured_at, id
            """,
            (seed_capture_threshold,),
        ).fetchall()
        for capture_id, domain in capture_rows:
            projector = active_registry.resolve(str(domain))
            if projector is None:
                blocked.add(f"capture:{domain}")
                continue
            capture = repository.get_capture(int(capture_id))
            repository.mark_repair_needed(capture.id, reason="archive_replay")
            outcome = repository.project_capture(
                capture,
                partial(projector, target),
            )
            if outcome.succeeded:
                captures_replayed += 1
            else:
                blocked.add(f"capture:{domain}")

        event_rows = source.execute(
            """
            SELECT id, event_type, payload_json FROM local_events
            WHERE id > ? ORDER BY id
            """,
            (seed_event_threshold,),
        ).fetchall()
        for event in event_rows:
            target.execute("SAVEPOINT local_event_projection")
            try:
                _project_local_event(target, event)
            except (ValueError, sqlite3.Error):
                target.execute("ROLLBACK TO local_event_projection")
                target.execute("RELEASE local_event_projection")
                blocked.add(f"local_event:{event[1]}")
            else:
                target.execute("RELEASE local_event_projection")
                events_replayed += 1
        target.commit()

        foreign_keys = target.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_keys:
            blocked.add("foreign_keys")

    try:
        # Power-stream projections also maintain deterministic cycling metrics
        # (NP, FTP provenance, IF/TSS and threshold estimates) outside the
        # analysis snapshot builder.  Rebuild them after all captures/events so
        # a replay of post-seed streams matches the live sync path.
        from opentrainer.sync.backfill_ftp import run_backfill  # noqa: PLC0415

        run_backfill(db_path=target_db, strict=True)
    except Exception as exc:
        blocked.add(f"cycling_derived:{type(exc).__name__}")

    with closing(sqlite3.connect(target_db)) as target, target:
        if target.execute("PRAGMA foreign_key_check").fetchall():
            blocked.add("foreign_keys")

    analysis_report: RebuildReport | None = None
    analysis_rebuilt = False
    try:
        resolved_as_of = as_of or datetime.now().astimezone().date()
        analysis_report = run_rebuild(
            _replay_config(target_db, raw_root, source_config),
            as_of=resolved_as_of,
            force=True,
        )
        analysis_rebuilt = True
    except Exception as exc:
        blocked.add(f"analysis:{type(exc).__name__}")

    with (
        closing(sqlite3.connect(source_db)) as source, source,
        closing(sqlite3.connect(target_db)) as target, target,
    ):
        table_comparisons = _compare_tables(source, target)
        aggregate_comparisons = _compare_aggregates(source, target)
        source_coverage = _coverage(source)
        target_coverage = _coverage(target)
        for table_comparison in table_comparisons:
            if (
                not table_comparison.content_match
                or table_comparison.natural_keys_match is False
            ):
                blocked.add(
                    _TABLE_DOMAINS.get(
                        table_comparison.table,
                        table_comparison.table,
                    )
                )
        for aggregate_comparison in aggregate_comparisons:
            if not aggregate_comparison.matched:
                blocked.add(aggregate_comparison.name.split(".", 1)[0])
        if source_coverage != target_coverage:
            blocked.add("coverage")

    schema = current_version(target_db)
    if schema != required_schema_version():
        blocked.add("schema")
    report = ReplayReport(
        success=not blocked,
        target_db=target_db,
        schema_version=schema,
        seed_capture_id=seed_capture_id,
        captures_replayed=captures_replayed,
        local_events_replayed=events_replayed,
        analysis_rebuilt=analysis_rebuilt,
        blocked_domains=tuple(sorted(blocked)),
        table_comparisons=table_comparisons,
        aggregate_comparisons=aggregate_comparisons,
        source_coverage=source_coverage,
        target_coverage=target_coverage,
        analysis_report=analysis_report,
        archive_verification=verification,
    )
    if blocked and raise_on_blocked:
        raise ReplayBlocked(report)
    return report
