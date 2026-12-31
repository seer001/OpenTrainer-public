"""Privacy-preserving local activity exports."""

from __future__ import annotations

import csv
import io
import math
import sqlite3
from html import escape
from typing import Any

from opentrainer.analysis import db
from opentrainer.api.errors import ApiError
from opentrainer.api.repositories.activities import ActivityFilters, list_activities
from opentrainer.api.repositories.activity_detail import get_activity
from opentrainer.config import Config


def _require_activity(config: Config, activity_id: int) -> dict[str, Any]:
    activity = get_activity(config, activity_id)
    if activity is None:
        raise ApiError("activity_not_found", "Activity was not found.", status_code=404)
    return activity


def _haversine_m(previous: tuple[float, float], current: tuple[float, float]) -> float:
    radius_m = 6_371_000.0
    lat1, lon1 = map(math.radians, previous)
    lat2, lon2 = map(math.radians, current)
    d_lat = lat2 - lat1
    d_lon = lon2 - lon1
    a = math.sin(d_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(d_lon / 2) ** 2
    return 2 * radius_m * math.asin(min(1.0, math.sqrt(a)))


def _cumulative_route_distances(points: list[dict[str, Any]]) -> list[float]:
    """Return cumulative GPS distance while preserving non-GPS stream rows."""
    distances: list[float] = []
    cumulative = 0.0
    previous: tuple[float, float] | None = None
    for point in points:
        lat = point.get("lat")
        lon = point.get("lon")
        if lat is not None and lon is not None:
            current = (float(lat), float(lon))
            if previous is not None:
                cumulative += _haversine_m(previous, current)
            previous = current
        distances.append(cumulative)
    return distances


def _projection_records(config: Config, activity_id: int) -> list[dict[str, Any]]:
    """Return every projected stream record without UI downsampling."""
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT timestamp, hr, pace_s_per_km, power_w, cadence_spm,
                   altitude_m, lat, lon, temperature_c
            FROM activity_records
            WHERE activity_id = ?
            ORDER BY timestamp
            """,
            (activity_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def _gpx_extensions(point: dict[str, Any]) -> str:
    trackpoint: list[str] = []
    if point.get("hr") is not None:
        trackpoint.append(f"<gpxtpx:hr>{int(point['hr'])}</gpxtpx:hr>")
    if point.get("cadence_spm") is not None:
        trackpoint.append(f"<gpxtpx:cad>{float(point['cadence_spm']):.2f}</gpxtpx:cad>")
    if point.get("temperature_c") is not None:
        trackpoint.append(
            f"<gpxtpx:atemp>{float(point['temperature_c']):.2f}</gpxtpx:atemp>"
        )
    extensions = (
        [f"<gpxtpx:TrackPointExtension>{''.join(trackpoint)}</gpxtpx:TrackPointExtension>"]
        if trackpoint
        else []
    )
    if point.get("power_w") is not None:
        extensions.append(f"<gtr:power_w>{float(point['power_w']):.2f}</gtr:power_w>")
    if point.get("pace_s_per_km") is not None:
        extensions.append(
            f"<gtr:pace_s_per_km>{float(point['pace_s_per_km']):.3f}</gtr:pace_s_per_km>"
        )
    return f"<extensions>{''.join(extensions)}</extensions>" if extensions else ""


def _tcx_extensions(point: dict[str, Any]) -> str:
    values: list[str] = []
    pace = point.get("pace_s_per_km")
    if pace is not None and float(pace) > 0:
        values.append(f"<Speed>{1000.0 / float(pace):.6f}</Speed>")
    if point.get("power_w") is not None:
        values.append(f"<Watts>{float(point['power_w']):.2f}</Watts>")
    if point.get("cadence_spm") is not None:
        values.append(f"<RunCadence>{float(point['cadence_spm']):.2f}</RunCadence>")
    if point.get("temperature_c") is not None:
        values.append(f"<Temperature>{float(point['temperature_c']):.2f}</Temperature>")
    if not values:
        return ""
    return (
        '<Extensions><TPX xmlns="http://www.garmin.com/xmlschemas/'
        f'ActivityExtension/v2">{"".join(values)}</TPX></Extensions>'
    )


def export_activity(config: Config, activity_id: int, file_format: str) -> tuple[str, str, str]:
    activity = _require_activity(config, activity_id)
    if file_format not in {"gpx", "tcx"}:
        raise ApiError(
            "invalid_export_format", "Only GPX and TCX exports are supported.", status_code=400
        )
    points = [
        point
        for point in _projection_records(config, activity_id)
        if point.get("lat") is not None and point.get("lon") is not None
    ]
    title = escape(str(activity.get("title") or activity.get("sport") or "activity"))
    start = str(activity["start_time"])
    if file_format == "gpx":
        body = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<gpx version="1.1" creator="opentrainer" '
            'xmlns="http://www.topografix.com/GPX/1/1" '
            'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1" '
            'xmlns:gtr="https://opentrainer.local/xmlschemas/ActivityExtension/v1">',
            f"<trk><name>{title}</name><trkseg>",
        ]
        for point in points:
            if point.get("lat") is None or point.get("lon") is None:
                continue
            elevation = (
                f"<ele>{float(point['altitude_m']):.3f}</ele>"
                if point.get("altitude_m") is not None
                else ""
            )
            body.append(
                f'<trkpt lat="{float(point["lat"]):.7f}" '
                f'lon="{float(point["lon"]):.7f}">{elevation}<time>'
                f'{escape(str(point["timestamp"]))}</time>{_gpx_extensions(point)}</trkpt>'
            )
        body.append("</trkseg></trk></gpx>")
        return "\n".join(body), "application/gpx+xml", f"activity-{activity_id}.gpx"
    sport = str(activity.get("sport") or "").lower()
    tcx_sport = (
        "Running"
        if "run" in sport
        else "Biking"
        if "cycl" in sport or "bik" in sport
        else "Other"
    )
    body = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<TrainingCenterDatabase '
        'xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2" '
        'xmlns:ns3="http://www.garmin.com/xmlschemas/ActivityExtension/v2">',
        f'<Activities><Activity Sport="{tcx_sport}">'
        f'<Id>{escape(start)}</Id><Lap StartTime="{escape(start)}">',
        f"<TotalTimeSeconds>{float(activity.get('duration_s') or 0):.1f}</TotalTimeSeconds>"
        f"<DistanceMeters>{float(activity.get('distance_m') or 0):.1f}</DistanceMeters><Track>",
    ]
    cumulative_distances = _cumulative_route_distances(points)
    for point, distance in zip(points, cumulative_distances, strict=False):
        position = ""
        if point.get("lat") is not None and point.get("lon") is not None:
            position = (
                "<Position>"
                f"<LatitudeDegrees>{float(point['lat']):.7f}</LatitudeDegrees>"
                f"<LongitudeDegrees>{float(point['lon']):.7f}</LongitudeDegrees>"
                "</Position>"
            )
        altitude = (
            f"<AltitudeMeters>{float(point['altitude_m']):.3f}</AltitudeMeters>"
            if point.get("altitude_m") is not None
            else ""
        )
        heart_rate = (
            f"<HeartRateBpm><Value>{int(point['hr'])}</Value></HeartRateBpm>"
            if point.get("hr") is not None
            else ""
        )
        cadence = (
            f"<Cadence>{int(round(float(point['cadence_spm'])))}</Cadence>"
            if point.get("cadence_spm") is not None
            else ""
        )
        body.append(
            f"<Trackpoint><Time>{escape(str(point['timestamp']))}</Time>{position}"
            f"{altitude}<DistanceMeters>{distance:.1f}</DistanceMeters>"
            f"{heart_rate}{cadence}{_tcx_extensions(point)}</Trackpoint>"
        )
    body.append("</Track></Lap></Activity></Activities></TrainingCenterDatabase>")
    return "\n".join(body), "application/vnd.garmin.tcx+xml", f"activity-{activity_id}.tcx"


def export_activities_csv(config: Config) -> str:
    rows: list[dict[str, Any]] = []
    page = 1
    while True:
        response = list_activities(config, ActivityFilters(page=page, page_size=200))
        rows.extend(response["items"])
        if len(rows) >= response["total"] or not response["items"]:
            break
        page += 1
    output = io.StringIO()
    fields = [
        "id",
        "date",
        "sport",
        "title",
        "distance_m",
        "duration_s",
        "pace_s_per_km",
        "load",
        "excluded",
    ]
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def export_health_csv(config: Config) -> str:
    """Export wellness, local notes, and health context without GPS/raw JSON."""
    fields = [
        "record_type",
        "date",
        "event_type",
        "title",
        "notes",
        "resting_hr",
        "sleep_score",
        "sleep_duration_s",
        "mental_state",
        "fatigue",
        "stress",
        "soreness",
        "start_date",
        "end_date",
        "severity",
        "body_part",
    ]
    rows: list[dict[str, Any]] = []
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        wellness = conn.execute(
            "SELECT date, resting_hr, sleep_score, sleep_duration_s "
            "FROM daily_wellness ORDER BY date"
        ).fetchall()
        notes = conn.execute(
            "SELECT date, mental_state, fatigue, stress, soreness, note "
            "FROM daily_notes ORDER BY date"
        ).fetchall()
        events = conn.execute(
            "SELECT event_type, start_date, end_date, severity, body_part, title, notes "
            "FROM health_events ORDER BY start_date, id"
        ).fetchall()
    rows.extend(
        {
            "record_type": "wellness",
            "date": row["date"],
            "resting_hr": row["resting_hr"],
            "sleep_score": row["sleep_score"],
            "sleep_duration_s": row["sleep_duration_s"],
        }
        for row in wellness
    )
    rows.extend(
        {
            "record_type": "daily_note",
            "date": row["date"],
            "notes": row["note"],
            "mental_state": row["mental_state"],
            "fatigue": row["fatigue"],
            "stress": row["stress"],
            "soreness": row["soreness"],
        }
        for row in notes
    )
    rows.extend(
        {
            "record_type": "health_event",
            "event_type": row["event_type"],
            "title": row["title"],
            "notes": row["notes"],
            "start_date": row["start_date"],
            "end_date": row["end_date"],
            "severity": row["severity"],
            "body_part": row["body_part"],
        }
        for row in events
    )
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()
