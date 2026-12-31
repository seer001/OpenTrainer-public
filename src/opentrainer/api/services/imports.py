"""Content-validated manual activity imports.

Manual uploads are intentionally kept separate from Garmin API/FIT sync.  The
payload is preserved under a content-addressed path, and the activity row is
written through the same natural-key/upsert rules used by the sync layer.
"""

from __future__ import annotations

import hashlib
import math
import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from opentrainer.analysis import db
from opentrainer.api.errors import ApiError
from opentrainer.archive.repository import ArchiveCapture, ArchiveRepository
from opentrainer.config import Config
from opentrainer.db.analysis_snapshots import mark_source_data_changed
from opentrainer.db.coordination import CoordinationBusy, maintenance_lock
from opentrainer.parsers.activity import parse_fit_activity
from opentrainer.sync.fit_import import (
    ImportSchemaMismatch,
    _activity_projection_present,
    _import_activity,
    require_current_import_schema,
    validate_fit_content,
)
from opentrainer.sync.upsert import Source, upsert_row

MAX_IMPORT_BYTES = 25 * 1024 * 1024
SUPPORTED_FORMATS = frozenset({"fit", "gpx", "tcx"})


@dataclass(frozen=True)
class ParsedUpload:
    row: dict[str, Any]
    records: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class ImportedProjection:
    activity_id: int
    duplicate_activity: bool


def _invalid(message: str, *, code: str = "invalid_upload", status_code: int = 422) -> ApiError:
    return ApiError(code, message, status_code=status_code)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _text(node: ET.Element, name: str) -> str | None:
    for child in node.iter():
        if _local_name(child.tag) == name.lower() and child.text:
            return child.text.strip()
    return None


def _float(value: str | None, field: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise _invalid(f"Upload contains an invalid {field} value.") from exc
    if not math.isfinite(number):
        raise _invalid(f"Upload contains an invalid {field} value.")
    return number


def _int(value: str | None, field: str) -> int | None:
    number = _float(value, field)
    return None if number is None else int(number)


def _timestamp(value: str | None, field: str = "timestamp") -> str | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise _invalid(f"Upload contains an invalid {field}.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat()


def _normalise_sport(value: str | None, default: str = "running") -> str:
    if not value:
        return default
    return value.strip().lower().replace(" ", "_") or default


def _valid_coordinate(value: float | None, field: str, low: float, high: float) -> float | None:
    if value is None:
        return None
    if not low <= value <= high:
        raise _invalid(f"Upload contains an invalid {field} coordinate.")
    return value


def _haversine_m(previous: tuple[float, float], current: tuple[float, float]) -> float:
    radius_m = 6_371_000.0
    lat1, lon1 = map(math.radians, previous)
    lat2, lon2 = map(math.radians, current)
    d_lat = lat2 - lat1
    d_lon = lon2 - lon1
    a = math.sin(d_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(d_lon / 2) ** 2
    return 2 * radius_m * math.asin(min(1.0, math.sqrt(a)))


def _summary_row(
    *,
    source: str,
    start_time: str,
    end_time: str | None,
    sport: str,
    distance_m: float,
    elevation_gain_m: float,
    heart_rates: list[int],
) -> dict[str, Any]:
    duration_s = None
    if end_time is not None:
        start = datetime.fromisoformat(start_time)
        end = datetime.fromisoformat(end_time)
        duration_s = max(0.0, (end - start).total_seconds())
    avg_hr = round(sum(heart_rates) / len(heart_rates)) if heart_rates else None
    return {
        # An upload has no provider id; the content hash is its identity and it
        # already dedupes at the archive layer.
        "source": source,
        "source_activity_id": None,
        "start_time": start_time,
        "end_time": end_time,
        "sport": sport,
        "sub_sport": None,
        "duration_s": duration_s,
        "distance_m": distance_m or None,
        "calories": None,
        "elevation_gain_m": elevation_gain_m or None,
        "avg_hr": avg_hr,
        "max_hr": max(heart_rates) if heart_rates else None,
        "min_hr": min(heart_rates) if heart_rates else None,
    }


def _parse_gpx(body: bytes) -> ParsedUpload:
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise _invalid("Upload is not valid GPX XML.") from exc
    points: list[dict[str, Any]] = []
    for node in root.iter():
        if _local_name(node.tag) != "trkpt":
            continue
        lat = _valid_coordinate(_float(node.attrib.get("lat"), "latitude"), "latitude", -90, 90)
        lon = _valid_coordinate(_float(node.attrib.get("lon"), "longitude"), "longitude", -180, 180)
        if lat is None or lon is None:
            raise _invalid("GPX trackpoint is missing latitude or longitude.")
        points.append(
            {
                "lat": lat,
                "lon": lon,
                "ele": _float(_text(node, "ele"), "elevation"),
                "timestamp": _timestamp(_text(node, "time")),
                "hr": _int(
                    _text(node, "hr") or _text(node, "heartrate") or _text(node, "heart_rate"),
                    "heart rate",
                ),
                "cadence_spm": _float(_text(node, "cad") or _text(node, "cadence"), "cadence"),
            }
        )
    if not points:
        raise _invalid("GPX does not contain any trackpoints.")
    start_time = next((point["timestamp"] for point in points if point["timestamp"]), None)
    if start_time is None:
        start_time = _timestamp(_text(root, "time"), "activity time")
    if start_time is None:
        raise _invalid("GPX does not contain a usable activity timestamp.")
    start = datetime.fromisoformat(start_time)
    records: list[dict[str, Any]] = []
    distance_m = 0.0
    elevation_gain_m = 0.0
    heart_rates: list[int] = []
    previous_coord: tuple[float, float] | None = None
    previous_ele: float | None = None
    for index, point in enumerate(points):
        timestamp = point["timestamp"] or (start + timedelta(seconds=index)).isoformat()
        coord = (point["lat"], point["lon"])
        if previous_coord is not None:
            distance_m += _haversine_m(previous_coord, coord)
        if point["ele"] is not None and previous_ele is not None:
            elevation_gain_m += max(0.0, point["ele"] - previous_ele)
        if point["hr"] is not None:
            heart_rates.append(point["hr"])
        records.append(
            {
                "timestamp": timestamp,
                "hr": point["hr"],
                "pace_s_per_km": None,
                "power_w": None,
                "cadence_spm": point["cadence_spm"],
                "altitude_m": point["ele"],
                "lat": point["lat"],
                "lon": point["lon"],
                "temperature_c": None,
            }
        )
        previous_coord = coord
        previous_ele = point["ele"]
    end_time = next((point["timestamp"] for point in reversed(points) if point["timestamp"]), None)
    sport = _normalise_sport(_text(root, "type"))
    return ParsedUpload(
        row=_summary_row(
            source="gpx",
            start_time=start_time,
            end_time=end_time,
            sport=sport,
            distance_m=distance_m,
            elevation_gain_m=elevation_gain_m,
            heart_rates=heart_rates,
        ),
        records=tuple(records),
    )


def _parse_tcx(body: bytes) -> ParsedUpload:
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise _invalid("Upload is not valid TCX XML.") from exc
    activity = next((node for node in root.iter() if _local_name(node.tag) == "activity"), None)
    if activity is None:
        raise _invalid("TCX does not contain an activity.")
    sport = _normalise_sport(activity.attrib.get("Sport"))
    points: list[dict[str, Any]] = []
    for node in activity.iter():
        if _local_name(node.tag) != "trackpoint":
            continue
        lat = _valid_coordinate(
            _float(_text(node, "latitudedegrees"), "latitude"), "latitude", -90, 90
        )
        lon = _valid_coordinate(
            _float(_text(node, "longitudedegrees"), "longitude"), "longitude", -180, 180
        )
        distance = _float(_text(node, "distancemeters"), "distance")
        ele = _float(_text(node, "altitudemeters"), "elevation")
        timestamp = _timestamp(_text(node, "time"))
        heart_rate = _int(_text(node, "value"), "heart rate")
        if lat is None or lon is None:
            raise _invalid("TCX trackpoint is missing latitude or longitude.")
        points.append(
            {
                "lat": lat,
                "lon": lon,
                "distance": distance,
                "ele": ele,
                "timestamp": timestamp,
                "hr": heart_rate,
                "cadence_spm": _float(_text(node, "cadence"), "cadence"),
            }
        )
    if not points:
        raise _invalid("TCX does not contain any trackpoints.")
    activity_id_time = _timestamp(_text(activity, "id"), "activity time")
    start_time = (
        next((point["timestamp"] for point in points if point["timestamp"]), None)
        or activity_id_time
    )
    if start_time is None:
        raise _invalid("TCX does not contain a usable activity timestamp.")
    start = datetime.fromisoformat(start_time)
    records: list[dict[str, Any]] = []
    distance_m = max((point["distance"] or 0.0 for point in points), default=0.0)
    elevation_gain_m = 0.0
    heart_rates: list[int] = []
    previous_coord: tuple[float, float] | None = None
    previous_ele: float | None = None
    if distance_m == 0.0:
        for point in points:
            coord = (point["lat"], point["lon"])
            if previous_coord is not None:
                distance_m += _haversine_m(previous_coord, coord)
            previous_coord = coord
    for index, point in enumerate(points):
        timestamp = point["timestamp"] or (start + timedelta(seconds=index)).isoformat()
        if point["ele"] is not None and previous_ele is not None:
            elevation_gain_m += max(0.0, point["ele"] - previous_ele)
        if point["hr"] is not None:
            heart_rates.append(point["hr"])
        records.append(
            {
                "timestamp": timestamp,
                "hr": point["hr"],
                "pace_s_per_km": None,
                "power_w": None,
                "cadence_spm": point["cadence_spm"],
                "altitude_m": point["ele"],
                "lat": point["lat"],
                "lon": point["lon"],
                "temperature_c": None,
            }
        )
        previous_ele = point["ele"]
    end_time = next((point["timestamp"] for point in reversed(points) if point["timestamp"]), None)
    return ParsedUpload(
        row=_summary_row(
            source="tcx",
            start_time=start_time,
            end_time=end_time,
            sport=sport,
            distance_m=distance_m,
            elevation_gain_m=elevation_gain_m,
            heart_rates=heart_rates,
        ),
        records=tuple(records),
    )


def _detect_format(body: bytes) -> str | None:
    if len(body) >= 12 and body[8:12] == b".FIT":
        return "fit"
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return None
    root_name = _local_name(root.tag)
    if root_name == "gpx":
        return "gpx"
    if root_name == "trainingcenterdatabase":
        return "tcx"
    return None


def _archive_domain(file_format: str) -> str:
    if file_format == "fit":
        return "fit_activity"
    return f"{file_format}_activity"


def _capture_upload(
    conn: sqlite3.Connection,
    raw_dir: Path,
    *,
    file_format: str,
    digest: str,
    body: bytes,
) -> tuple[ArchiveCapture, bool]:
    """Return the one manual capture for this format/SHA."""

    domain = _archive_domain(file_format)
    repository = ArchiveRepository(conn, raw_dir)
    existing = conn.execute(
        """
        SELECT id
        FROM archive_captures
        WHERE domain = ?
          AND source = 'manual_upload'
          AND blob_sha256 = ?
        ORDER BY id
        LIMIT 1
        """,
        (domain, digest),
    ).fetchone()
    if existing is not None:
        return repository.get_capture(int(existing[0])), True
    media_type = {
        "fit": "application/vnd.ant.fit",
        "gpx": "application/gpx+xml",
        "tcx": "application/vnd.garmin.tcx+xml",
    }[file_format]
    return (
        repository.capture_bytes(
            body,
            domain=domain,
            source="manual_upload",
            source_key=digest,
            parser_name=f"manual_{file_format}",
            parser_version="1",
            coverage_provenance="imported_file",
            media_type=media_type,
            metadata={"format": file_format},
        ),
        False,
    )


def _find_activity_id(conn: sqlite3.Connection, row: dict[str, Any]) -> int | None:
    result = conn.execute(
        "SELECT id FROM activities WHERE start_time = ? AND sport = ?",
        (row["start_time"], row["sport"]),
    ).fetchone()
    return int(result[0]) if result is not None else None


def _insert_records(
    conn: sqlite3.Connection,
    activity_id: int,
    records: tuple[dict[str, Any], ...],
    *,
    source: str,
    archive_capture_id: int,
) -> None:
    """Insert manual records with the same conservative precedence as summary.

    Manual GPX/TCX values fill missing source data but do not replace an
    existing non-null Garmin/FIT value at the same natural key.
    """

    for record in records:
        conn.execute(
            """
            INSERT INTO activity_records (
                activity_id, timestamp, hr, pace_s_per_km, power_w, cadence_spm,
                altitude_m, lat, lon, temperature_c
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(activity_id, timestamp) DO UPDATE SET
                hr = COALESCE(activity_records.hr, excluded.hr),
                pace_s_per_km = COALESCE(
                    activity_records.pace_s_per_km, excluded.pace_s_per_km
                ),
                power_w = COALESCE(activity_records.power_w, excluded.power_w),
                cadence_spm = COALESCE(
                    activity_records.cadence_spm, excluded.cadence_spm
                ),
                altitude_m = COALESCE(
                    activity_records.altitude_m, excluded.altitude_m
                ),
                lat = COALESCE(activity_records.lat, excluded.lat),
                lon = COALESCE(activity_records.lon, excluded.lon),
                temperature_c = COALESCE(
                    activity_records.temperature_c, excluded.temperature_c
                )
            """,
            (
                activity_id,
                record["timestamp"],
                record.get("hr"),
                record.get("pace_s_per_km"),
                record.get("power_w"),
                record.get("cadence_spm"),
                record.get("altitude_m"),
                record.get("lat"),
                record.get("lon"),
                record.get("temperature_c"),
            ),
        )
    now = datetime.now(UTC).isoformat()
    conn.execute(
        """
        INSERT INTO activity_data_coverage (
            activity_id, domain, state, source, parser_version, item_count,
            archive_capture_id, checked_at, last_success_at
        ) VALUES (?, 'records', ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(activity_id, domain) DO UPDATE SET
            state = excluded.state,
            source = excluded.source,
            parser_version = excluded.parser_version,
            item_count = excluded.item_count,
            archive_capture_id = excluded.archive_capture_id,
            checked_at = excluded.checked_at,
            last_success_at = excluded.last_success_at,
            error_code = NULL,
            error_message = NULL
        """,
        (
            activity_id,
            "complete" if records else "not_provided",
            source,
            f"{source}:v1",
            len(records),
            archive_capture_id,
            now,
            now,
        ),
    )
    mark_source_data_changed(conn)


def _parse_archived_upload(
    file_format: str,
    capture: ArchiveCapture,
) -> ParsedUpload:
    if file_format == "fit":
        validate_fit_content(capture.path)
        row = parse_fit_activity(capture.path)
        if not row.get("start_time") or not row.get("sport"):
            raise _invalid("FIT does not contain an activity session.")
        row["fit_file_path"] = str(capture.path)
        return ParsedUpload(row=row, records=())
    body = capture.path.read_bytes()
    return _parse_gpx(body) if file_format == "gpx" else _parse_tcx(body)


def _records_present(
    conn: sqlite3.Connection,
    activity_id: int,
    records: tuple[dict[str, Any], ...],
) -> bool:
    timestamps = {
        str(record["timestamp"])
        for record in records
        if record.get("timestamp") is not None
    }
    if not timestamps:
        return True
    projected = {
        str(row[0])
        for row in conn.execute(
            "SELECT timestamp FROM activity_records WHERE activity_id = ?",
            (activity_id,),
        ).fetchall()
    }
    return timestamps.issubset(projected)


def _projection_present(
    conn: sqlite3.Connection,
    file_format: str,
    capture: ArchiveCapture,
    parsed: ParsedUpload,
) -> bool:
    if file_format == "fit":
        return _activity_projection_present(conn, capture.path)
    activity_id = _find_activity_id(conn, parsed.row)
    if activity_id is None or not _records_present(
        conn, activity_id, parsed.records
    ):
        return False
    coverage = conn.execute(
        """
        SELECT state, item_count, archive_capture_id
        FROM activity_data_coverage
        WHERE activity_id = ? AND domain = 'records'
        """,
        (activity_id,),
    ).fetchone()
    return coverage == (
        "complete" if parsed.records else "not_provided",
        len(parsed.records),
        capture.id,
    )


def _project_upload(
    conn: sqlite3.Connection,
    file_format: str,
    capture: ArchiveCapture,
    parsed: ParsedUpload,
) -> ImportedProjection:
    existing_id = _find_activity_id(conn, parsed.row)
    if file_format == "fit":
        _import_activity(
            conn,
            capture.path,
            source="manual_fit",
            archive_capture_id=capture.id,
        )
    else:
        upsert_row(
            conn,
            "activities",
            parsed.row,
            ["start_time", "sport"],
            source=Source.MANUAL,
        )
        activity_id = _find_activity_id(conn, parsed.row)
        if activity_id is None:
            raise RuntimeError("imported activity projection is missing")
        _insert_records(
            conn,
            activity_id,
            parsed.records,
            source=f"manual_{file_format}",
            archive_capture_id=capture.id,
        )
    activity_id = _find_activity_id(conn, parsed.row)
    if activity_id is None:
        raise RuntimeError("imported activity projection is missing")
    return ImportedProjection(
        activity_id=activity_id,
        duplicate_activity=existing_id is not None,
    )


def _schema_mismatch(exc: ImportSchemaMismatch) -> ApiError:
    return ApiError(
        "schema_mismatch",
        "The database schema does not match this application build.",
        status_code=409,
        details={
            "current_schema_version": exc.current_schema_version,
            "required_schema_version": exc.required_schema_version,
            "maintenance": "schema_upgrade_required"
            if exc.current_schema_version < exc.required_schema_version
            else "application_upgrade_required",
        },
    )


def import_upload(config: Config, file_format: str, body: bytes) -> dict[str, Any]:
    selected = file_format.lower().strip()
    if selected not in SUPPORTED_FORMATS:
        raise _invalid(
            "Only FIT, GPX, and TCX uploads are supported.",
            code="unsupported_upload_type",
            status_code=400,
        )
    if len(body) > MAX_IMPORT_BYTES:
        raise _invalid(
            "Upload exceeds the 25 MiB size limit.",
            code="upload_too_large",
            status_code=413,
        )
    if not body:
        raise _invalid("Upload is empty.")
    detected = _detect_format(body)
    if detected != selected:
        raise _invalid(
            "Upload content does not match the selected format.",
            code="upload_type_mismatch",
            status_code=415,
        )

    try:
        require_current_import_schema(config.db_path)
    except ImportSchemaMismatch as exc:
        raise _schema_mismatch(exc) from exc

    digest = hashlib.sha256(body).hexdigest()
    outcome = None
    parsed_cache: ParsedUpload | None = None
    projection: ImportedProjection | None = None
    try:
        with maintenance_lock(config.db_path):
            try:
                require_current_import_schema(config.db_path)
            except ImportSchemaMismatch as exc:
                raise _schema_mismatch(exc) from exc
            with db.connect(config) as conn:
                conn.execute("PRAGMA foreign_keys = ON")
                capture, _duplicate_capture = _capture_upload(
                    conn,
                    config.raw_dir,
                    file_format=selected,
                    digest=digest,
                    body=body,
                )
                repository = ArchiveRepository(conn, config.raw_dir)

                def parse_once(current: ArchiveCapture) -> ParsedUpload:
                    nonlocal parsed_cache
                    if parsed_cache is None:
                        parsed_cache = _parse_archived_upload(selected, current)
                    return parsed_cache

                outcome = repository.project_capture(
                    capture,
                    lambda current: _project_upload(
                        conn,
                        selected,
                        current,
                        parse_once(current),
                    ),
                    projection_present=lambda current: _projection_present(
                        conn,
                        selected,
                        current,
                        parse_once(current),
                    ),
                )
                if outcome.succeeded:
                    if outcome.value is not None:
                        projection = outcome.value
                    else:
                        parsed = parse_once(outcome.capture)
                        activity_id = _find_activity_id(conn, parsed.row)
                        if activity_id is not None:
                            projection = ImportedProjection(
                                activity_id=activity_id,
                                duplicate_activity=True,
                            )
    except CoordinationBusy as exc:
        raise ApiError(
            "maintenance_busy",
            "Another database maintenance operation is in progress.",
            status_code=409,
            details={"maintenance": "retry_later"},
        ) from exc
    except ApiError:
        raise
    except (OSError, sqlite3.Error) as exc:
        raise ApiError(
            "import_storage_failed",
            "The upload could not be archived safely.",
            status_code=500,
        ) from exc

    assert outcome is not None
    if not outcome.succeeded:
        raise _invalid(
            f"The {selected.upper()} upload is malformed or incomplete.",
            code=f"malformed_{selected}",
            status_code=422,
        )

    if projection is None:
        raise ApiError(
            "import_projection_missing",
            "The archived upload has no activity projection.",
            status_code=500,
        )
    status = {
        "already_projected": "duplicate",
        "repaired": "repaired",
        "parsed": "imported",
    }[outcome.status]
    return {
        "format": selected,
        "status": status,
        "sha256": digest,
        "activity_id": projection.activity_id,
        "duplicate_activity": projection.duplicate_activity,
        "raw_preserved": True,
    }
