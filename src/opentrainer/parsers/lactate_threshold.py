"""Parse Garmin lactate-threshold payloads into `lt_estimates` rows (method='garmin').

Two shapes from the `/biometric-service` endpoints:
- latest:  {"speed_and_heart_rate": {...heartRate, speed...}, "power": {...FTP...}}
- range:   {"speed": [{"updatedDate", "value", "series"}, ...]}  -- LT-speed history only

Units: `lactateThresholdSpeed` ("speed"/"value") uses tenths of metres per
second. We multiply by `_GARMIN_SPEED_FACTOR` to get m/s, store that in
`lt_speed_mps`, and derive `lt_pace_s_per_km` from it (guarded to a
plausible running band).
"""

from __future__ import annotations

import json
from typing import Any

# Garmin's lactateThresholdSpeed uses tenths of metres per second.
_GARMIN_SPEED_FACTOR = 10.0
# Plausible running speed band (m/s): ~2:46/km (6.0) to ~11:07/km (1.5).
_SPEED_MIN_MPS = 1.5
_SPEED_MAX_MPS = 6.0
LACTATE_THRESHOLD_LATEST_PARSER_VERSION = "2"

_POWER_SPORTS = {
    "run": "running",
    "running": "running",
    "trail_running": "running",
    "track_running": "running",
    "treadmill_running": "running",
    "bike": "cycling",
    "biking": "cycling",
    "cycling": "cycling",
    "road_biking": "cycling",
    "indoor_cycling": "cycling",
    "virtual_ride": "cycling",
}


def _speed_mps(raw: Any) -> float | None:
    """True m/s from Garmin's scaled lactateThresholdSpeed (raw * 10), or None if non-numeric."""
    try:
        return float(raw) * _GARMIN_SPEED_FACTOR
    except (TypeError, ValueError):
        return None


def _pace_from_speed(speed_mps: float | None) -> float | None:
    """s/km from true m/s, only when within a plausible running band (else None)."""
    if speed_mps is None or not (_SPEED_MIN_MPS <= speed_mps <= _SPEED_MAX_MPS):
        return None
    return 1000.0 / speed_mps


def _latest_row(
    *,
    day: str,
    sport: str,
    raw_json: str,
) -> dict[str, Any]:
    return {
        "date": day,
        "activity_id": None,
        "method": "garmin",
        "sport": sport,
        "lthr_bpm": None,
        "lt_speed_mps": None,
        "lt_pace_s_per_km": None,
        "lt_power_w": None,
        "quality": "ok",
        "raw_json": raw_json,
    }


def _calendar_day(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    return value[:10]


def _power_sport(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return _POWER_SPORTS.get(value.strip().lower())


def parse_lactate_threshold_latest_rows(
    payload: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Split Garmin's latest envelope into dated, sport-owned estimates.

    The response is not intrinsically one running row: speed/HR can carry both
    running and cycling thresholds, while the power block declares its own
    sport and may have a different timestamp. Unknown or stale power is kept
    out of analytical ownership rather than guessed.
    """

    if not payload:
        return []
    shr = payload.get("speed_and_heart_rate") or {}
    power = payload.get("power") or {}
    if not isinstance(shr, dict) or not isinstance(power, dict):
        return []

    raw_json = json.dumps(payload, ensure_ascii=False)
    rows: dict[tuple[str, str], dict[str, Any]] = {}

    shr_day = _calendar_day(shr.get("calendarDate"))
    speed = _speed_mps(shr.get("speed"))
    if shr_day is not None and (shr.get("heartRate") is not None or speed is not None):
        running = _latest_row(day=shr_day, sport="running", raw_json=raw_json)
        running.update(
            {
                "lthr_bpm": shr.get("heartRate"),
                "lt_speed_mps": speed,
                "lt_pace_s_per_km": _pace_from_speed(speed),
            }
        )
        rows[(shr_day, "running")] = running

    if shr_day is not None and shr.get("heartRateCycling") is not None:
        cycling = _latest_row(day=shr_day, sport="cycling", raw_json=raw_json)
        cycling["lthr_bpm"] = shr.get("heartRateCycling")
        rows[(shr_day, "cycling")] = cycling

    power_day = _calendar_day(power.get("calendarDate"))
    power_sport = _power_sport(power.get("sport"))
    power_value = power.get("functionalThresholdPower")
    if (
        power_day is not None
        and power_sport is not None
        and power_value is not None
        and power.get("isStale") is not True
    ):
        key = (power_day, power_sport)
        owned = rows.setdefault(
            key,
            _latest_row(day=power_day, sport=power_sport, raw_json=raw_json),
        )
        owned["lt_power_w"] = power_value

    sport_order = {"running": 0, "cycling": 1}
    return sorted(
        rows.values(),
        key=lambda row: (row["date"], sport_order.get(str(row["sport"]), 99)),
    )


def parse_lactate_threshold_latest(
    payload: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Compatibility view of the first running-owned latest estimate.

    Projection code must use :func:`parse_lactate_threshold_latest_rows` so it
    does not discard cycling observations from the same envelope.
    """

    rows = parse_lactate_threshold_latest_rows(payload)
    return next((row for row in rows if row["sport"] == "running"), rows[0] if rows else None)


def parse_lactate_threshold_range(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Map the range `{"speed": [...]}` history to LT-speed-only rows (HR/FTP NULL)."""
    if not payload:
        return []
    out: list[dict[str, Any]] = []
    for e in payload.get("speed") or []:
        date_raw = e.get("updatedDate") or e.get("from")
        if not date_raw:
            continue
        speed = _speed_mps(e.get("value"))
        out.append({
            "date": date_raw[:10],
            "activity_id": None,
            "method": "garmin",
            "sport": e.get("series") or "running",
            "lthr_bpm": None,
            "lt_speed_mps": speed,
            "lt_pace_s_per_km": _pace_from_speed(speed),
            "lt_power_w": None,
            "quality": "ok",
            "raw_json": None,
        })
    return out
