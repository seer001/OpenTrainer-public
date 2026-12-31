"""Recovery-domain services and physiological history projections."""

from __future__ import annotations

import math
import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pandas as pd

from opentrainer.analysis import db, metrics
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.analysis import (
    finite_or_none,
    get_daily_note,
    load_daily_analysis,
)
from opentrainer.api.repositories.athlete import stated_height_cm
from opentrainer.config import Config


def _recovery_load_frame(config: Config, as_of: date) -> pd.DataFrame:
    rows = load_daily_analysis(config, to_date=as_of)
    if not rows:
        return pd.DataFrame(columns=["ctl", "atl", "tsb"])
    frame = pd.DataFrame(rows)
    frame["date"] = pd.to_datetime(frame["date"])
    return frame.set_index("date")


def _recovery_status_dict(status: metrics.RecoveryStatus) -> dict[str, Any]:
    return ensure_json_safe(
        {
            "score": status.score,
            "light": status.light,
            "components": status.components,
            "source_dates": status.source_dates,
            "freshness": status.freshness,
            "missing_reasons": list(status.missing_reasons),
            "subjective": status.subjective,
            "active_health_events": list(status.active_health_events),
            "algorithm_version": status.algorithm_version,
        }
    )


def recovery(config: Config, as_of: date) -> dict[str, Any]:
    wellness = db.load_wellness(config)
    hrv = db.load_hrv(config)
    notes = db.load_daily_notes(config)
    events = db.load_health_events(config)
    status = metrics.recovery_status(
        wellness,
        hrv,
        _recovery_load_frame(config, as_of),
        as_of=as_of,
        daily_notes=notes,
        health_events=events,
    )
    note = get_daily_note(config, as_of)
    return ensure_json_safe(
        {
            "date": as_of,
            "status": _recovery_status_dict(status),
            "note": note,
            "health_events": list(status.active_health_events),
        }
    )


def recovery_history(config: Config, from_date: date, to_date: date) -> dict[str, Any]:
    if from_date > to_date:
        raise ApiError(
            "invalid_date_range",
            "The from date must not be later than the to date.",
            status_code=400,
        )
    analysis_rows = load_daily_analysis(config, from_date=from_date, to_date=to_date)
    analysis_by_date = {str(row["date"]): row for row in analysis_rows}

    wellness = db.load_wellness(config)
    hrv = db.load_hrv(config)
    weight = db.load_weight(config)
    debt = metrics.sleep_debt(wellness)

    def frame_by_date(frame: pd.DataFrame) -> dict[str, dict[str, Any]]:
        if frame.empty:
            return {}
        rows: dict[str, dict[str, Any]] = {}
        for _, row in frame.iterrows():
            row_date = row["date"]
            # Historical SQLite tables allowed a NULL TEXT primary key. Pandas
            # projects that value as NaT; it is missing data, not a date that
            # can participate in a range comparison.
            if pd.isna(row_date):
                continue
            if isinstance(row_date, pd.Timestamp):
                row_date = row_date.date()
            if not isinstance(row_date, date):
                continue
            if from_date <= row_date <= to_date:
                rows[row_date.isoformat()] = row.to_dict()
        return rows

    wellness_by_date = frame_by_date(wellness)
    hrv_by_date = frame_by_date(hrv)
    weight_by_date = frame_by_date(weight)
    debt_by_date = frame_by_date(debt)

    def number(row: dict[str, Any] | None, key: str) -> float | None:
        if row is None:
            return None
        value = row.get(key)
        if value is None or pd.isna(value):
            return None
        return float(value)

    points: list[dict[str, Any]] = []
    day = from_date
    while day <= to_date:
        date_key = day.isoformat()
        analysis_row = analysis_by_date.get(date_key)
        wellness_row = wellness_by_date.get(date_key)
        hrv_row = hrv_by_date.get(date_key)
        weight_row = weight_by_date.get(date_key)
        sleep_duration_s = number(wellness_row, "sleep_duration_s")
        # Missing is unknown, not a zero-hour night. Charts should break here.
        sleep_debt_h = (
            number(debt_by_date.get(date_key), "debt_h")
            if sleep_duration_s is not None
            else None
        )
        recovery_band = analysis_row.get("recovery_band") if analysis_row else None
        points.append(
            {
                "date": date_key,
                "score": number(analysis_row, "recovery_score"),
                "light": recovery_band or "unknown",
                "resting_hr_bpm": number(wellness_row, "resting_hr"),
                "hrv_last_night_ms": number(hrv_row, "last_night_avg_ms"),
                "hrv_weekly_avg_ms": number(hrv_row, "weekly_avg_ms"),
                "sleep_duration_h": (
                    sleep_duration_s / 3600.0 if sleep_duration_s is not None else None
                ),
                "sleep_debt_h": sleep_debt_h,
                "weight_kg": number(weight_row, "weight_kg"),
                "body_fat_pct": number(weight_row, "body_fat_pct"),
                "algorithm_version": (
                    str(analysis_row["algorithm_version"]) if analysis_row else None
                ),
            }
        )
        day += timedelta(days=1)
    return ensure_json_safe(
        {
            "from": from_date,
            "to": to_date,
            "points": points,
            "source": "daily_analysis+wellness+hrv_nightly+weight_log",
        }
    )


def _text_or_none(value: Any) -> str | None:
    """Pandas turns a NULL TEXT column into NaN, and NaN is truthy — so
    `value or None` would hand a float to a string field."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    text = str(value).strip()
    return text or None


def body_measurements(
    config: Config, from_date: date, to_date: date
) -> dict[str, Any]:
    """Body composition over a window, newest last."""
    if from_date > to_date:
        raise ApiError(
            "invalid_date_range",
            "The from date must not be later than the to date.",
            status_code=400,
        )
    frame = db.load_weight(config)
    items: list[dict[str, Any]] = []
    if not frame.empty:
        window = frame[(frame["date"] >= from_date) & (frame["date"] <= to_date)]
        for row in window.to_dict("records"):
            items.append(
                {
                    "date": row["date"].isoformat(),
                    "weight_kg": finite_or_none(row.get("weight_kg")),
                    "body_fat_pct": finite_or_none(row.get("body_fat_pct")),
                    "muscle_mass_kg": finite_or_none(row.get("muscle_mass_kg")),
                    "body_water_pct": finite_or_none(row.get("body_water_pct")),
                    "bmi": finite_or_none(row.get("bmi")),
                    "source": _text_or_none(row.get("source")) or "manual",
                    "note": _text_or_none(row.get("note")),
                }
            )
    return {
        "from": from_date.isoformat(),
        "to": to_date.isoformat(),
        "items": items,
    }


def upsert_body_measurement(
    config: Config, day: date, payload: dict[str, Any]
) -> dict[str, Any]:
    """Record one day. `source` is 'manual' — this is an entry, not a device read."""
    row = {**payload, "date": day.isoformat(), "source": "manual"}
    if row.get("bmi") is None:
        # A body-composition scanner reports BMI; a bathroom scale does not.
        # Derive it only when the athlete has stated a height — never guess one.
        height_cm = stated_height_cm(config)
        if height_cm:
            metres = height_cm / 100
            row["bmi"] = round(float(row["weight_kg"]) / (metres * metres), 2)
    db.upsert_weight(config, row)
    saved = body_measurements(config, day, day)["items"]
    if not saved:  # pragma: no cover - the write above just succeeded
        raise ApiError(
            "body_measurement_not_found",
            "The measurement was not stored.",
            status_code=500,
        )
    return saved[0]


def delete_body_measurement(config: Config, day: date) -> None:
    if not db.delete_weight(config, day.isoformat()):
        raise ApiError(
            "body_measurement_not_found",
            "No body measurement was recorded on that date.",
            status_code=404,
            details={"date": day.isoformat()},
        )


_INTRADAY_SERIES: dict[str, tuple[str, str, str]] = {
    # name -> (table, value column, unit)
    "hr": ("intraday_hr", "hr", "bpm"),
    "stress": ("intraday_stress", "stress_score", ""),
    "spo2": ("intraday_spo2", "spo2_pct", "%"),
}

# A full day of two-minute samples is ~720 points per series. Three series at
# that density is comfortable for a chart; a wider window is not, so the
# endpoint takes a single day rather than a range.
_INTRADAY_MAX_POINTS = 1440


def latest_intraday_day(config: Config) -> date | None:
    """The newest local day that actually has samples.

    Not today: the daily sync runs at 05:30, so between midnight and then
    today's tables are empty and defaulting to it shows an empty chart for a
    reason that has nothing to do with the athlete.
    """
    newest: str | None = None
    with db.connect(config) as conn:
        for table, _column, _unit in _INTRADAY_SERIES.values():
            try:
                row = conn.execute(f"SELECT MAX(timestamp) FROM {table}").fetchone()  # noqa: S608
            except sqlite3.OperationalError as exc:
                if "no such table" not in str(exc).lower():
                    raise
                continue
            if row and row[0] and (newest is None or row[0] > newest):
                newest = row[0]
    if not newest:
        return None
    try:
        return datetime.fromisoformat(newest).astimezone().date()
    except ValueError:
        return None


def intraday(config: Config, day: date, series: tuple[str, ...] | None = None) -> dict[str, Any]:
    """One day of continuous heart rate, stress and blood-oxygen samples.

    These tables were populated daily and had no endpoint at all, so nothing in
    the application could reach them — the daily wellness summary is derived
    from these samples, but the samples themselves were write-only.
    """
    wanted = tuple(series) if series else tuple(_INTRADAY_SERIES)
    unknown = [name for name in wanted if name not in _INTRADAY_SERIES]
    if unknown:
        raise ApiError(
            "unknown_series",
            "Unknown intraday series requested.",
            status_code=400,
            details={"unknown": sorted(unknown), "allowed": sorted(_INTRADAY_SERIES)},
        )

    # Samples are stored as ISO-8601 UTC. A local calendar day is a UTC window
    # offset by the local zone, so the bounds are built from local midnight
    # rather than by comparing date prefixes — which would silently shift the
    # day for anyone not on UTC.
    start_local = datetime.combine(day, time.min).astimezone()
    end_local = start_local + timedelta(days=1)
    lower = start_local.astimezone(UTC).isoformat()
    upper = end_local.astimezone(UTC).isoformat()

    out: dict[str, Any] = {"date": day.isoformat(), "series": {}}
    with db.connect(config) as conn:
        for name in wanted:
            table, column, unit = _INTRADAY_SERIES[name]
            try:
                rows = conn.execute(
                    f"SELECT timestamp, {column} FROM {table} "  # noqa: S608 - fixed names
                    "WHERE timestamp >= ? AND timestamp < ? ORDER BY timestamp "
                    "LIMIT ?",
                    (lower, upper, _INTRADAY_MAX_POINTS),
                ).fetchall()
            except sqlite3.OperationalError as exc:
                if "no such table" not in str(exc).lower():
                    raise
                rows = []
            out["series"][name] = {
                "unit": unit,
                "points": [{"timestamp": row[0], "value": row[1]} for row in rows],
            }
    return ensure_json_safe(out)


def list_races(config: Config) -> dict[str, Any]:
    """Races the athlete has marked, newest first.

    The table, the insert and the local-event bookkeeping have all existed
    since the schema did, and nothing ever reached them — no endpoint, no
    interface, zero rows. Without a race there is nothing to calibrate the
    VO2max correction factor against and nothing for a prediction to be
    checked by, which is why every prognosis reads "估算基礎 · 依據已久".
    """
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT r.id, r.date, r.distance_m, r.duration_s, r.name,
                   r.placement, r.field_size, r.activity_id, r.note
            FROM races AS r
            ORDER BY r.date DESC, r.id DESC
            """
        ).fetchall()
    return ensure_json_safe({"items": [dict(row) for row in rows]})


def create_race(config: Config, payload: dict[str, Any]) -> dict[str, Any]:
    """Record a race, optionally derived from an activity the athlete ran.

    Distance and duration are required because a race with neither cannot
    calibrate anything — which is the whole reason to record one.
    """
    distance = payload.get("distance_m")
    duration = payload.get("duration_s")
    if not distance or not duration or distance <= 0 or duration <= 0:
        raise ApiError(
            "invalid_race",
            "A race needs a positive distance and duration.",
            status_code=422,
            details={"distance_m": distance, "duration_s": duration},
        )
    activity_id = payload.get("activity_id")
    if activity_id is not None:
        with db.connect(config) as conn:
            exists = conn.execute(
                "SELECT 1 FROM activities WHERE id = ?", (int(activity_id),)
            ).fetchone()
        if exists is None:
            raise ApiError(
                "activity_not_found",
                "That activity does not exist.",
                status_code=404,
                details={"activity_id": activity_id},
            )
    race_id = db.insert_race(config, payload)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM races WHERE id = ?", (race_id,)).fetchone()
    assert row is not None
    return ensure_json_safe(dict(row))


def delete_race(config: Config, race_id: int) -> dict[str, Any]:
    with db.connect(config) as conn:
        exists = conn.execute("SELECT 1 FROM races WHERE id = ?", (race_id,)).fetchone()
    if exists is None:
        raise ApiError(
            "race_not_found",
            "That race does not exist.",
            status_code=404,
            details={"race_id": race_id},
        )
    db.delete_race(config, race_id)
    return {"id": race_id, "deleted": True}


def _split_distance_m(km: float) -> float:
    if not 0.1 <= km <= 42.2:
        raise ApiError(
            "invalid_split_distance",
            "Split distance must be between 0.1 and 42.2 km.",
            status_code=400,
            details={"km": km},
        )
    return km * 1000.0


def auto_splits(config: Config, activity_id: int, km: float = 1.0) -> dict[str, Any]:
    """Even splits computed from the record stream.

    Garmin's own laps are whatever the athlete configured — a 7.06 km lap
    followed by a 0.20 km one is entirely possible — so they answer "when did
    I press the button", not "how did the pace hold up". Evenly spaced splits
    answer the second question, and are shown beside the recorded laps.

    Computed on request rather than stored: the records are already on disk for
    every activity, the arithmetic is trivial, and a table would be one more
    thing to keep in step with a reparse.
    """
    target = _split_distance_m(km)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        exists = conn.execute("SELECT 1 FROM activities WHERE id = ?", (activity_id,)).fetchone()
        if exists is None:
            raise ApiError(
                "activity_not_found",
                "That activity does not exist.",
                status_code=404,
                details={"activity_id": activity_id},
            )
        try:
            rows = conn.execute(
                "SELECT timestamp, pace_s_per_km, hr, altitude_m, distance_m "
                "FROM activity_records WHERE activity_id = ? ORDER BY timestamp",
                (activity_id,),
            ).fetchall()
            has_distance = any(
                isinstance(row["distance_m"], (int, float)) for row in rows
            )
        except sqlite3.OperationalError as exc:
            if "no such column" not in str(exc).lower():
                raise
            rows = conn.execute(
                "SELECT timestamp, pace_s_per_km, hr, altitude_m FROM activity_records "
                "WHERE activity_id = ? ORDER BY timestamp",
                (activity_id,),
            ).fetchall()
            has_distance = False

    if has_distance:
        return _splits_from_distance(activity_id, rows, target)

    splits: list[dict[str, Any]] = []
    covered = 0.0
    elapsed = 0.0
    hr_sum = 0.0
    hr_n = 0
    climb = 0.0
    previous_alt: float | None = None
    previous_ts: datetime | None = None

    for row in rows:
        try:
            stamp = datetime.fromisoformat(str(row["timestamp"]))
        except ValueError:
            continue
        step = 0.0 if previous_ts is None else (stamp - previous_ts).total_seconds()
        previous_ts = stamp
        # A gap larger than a few minutes is a pause, not running: counting it
        # would make the split it lands in look far slower than it was.
        if step <= 0 or step > 300:
            continue
        pace = row["pace_s_per_km"]
        if pace is None or not isinstance(pace, (int, float)) or pace <= 0:
            continue
        covered += (step / float(pace)) * 1000.0
        elapsed += step
        if row["hr"] is not None:
            hr_sum += float(row["hr"])
            hr_n += 1
        altitude = row["altitude_m"]
        if isinstance(altitude, (int, float)):
            if previous_alt is not None and altitude > previous_alt:
                climb += altitude - previous_alt
            previous_alt = float(altitude)
        while covered >= target:
            splits.append(
                {
                    "split_index": len(splits) + 1,
                    "distance_m": target,
                    "duration_s": elapsed * (target / covered),
                    "avg_hr": round(hr_sum / hr_n) if hr_n else None,
                    "avg_pace_s_per_km": (elapsed * (target / covered)) / (target / 1000.0),
                    "elevation_gain_m": climb,
                }
            )
            leftover = covered - target
            elapsed *= leftover / covered if covered else 0.0
            covered = leftover
            hr_sum, hr_n, climb = 0.0, 0, 0.0

    # The tail is a partial split and is reported as one rather than padded to
    # a full one, which would misstate its pace.
    if covered > 0 and elapsed > 0:
        splits.append(
            {
                "split_index": len(splits) + 1,
                "distance_m": covered,
                "duration_s": elapsed,
                "avg_hr": round(hr_sum / hr_n) if hr_n else None,
                "avg_pace_s_per_km": elapsed / (covered / 1000.0),
                "elevation_gain_m": climb,
            }
        )

    return ensure_json_safe(
        {
            "activity_id": activity_id,
            "split_distance_m": target,
            "items": splits,
            # Integrating pace over time drifts by roughly 1% over a 7 km run.
            # Named so a reader can tell an approximation from a measurement.
            "source": "integrated_from_pace",
        }
    )


def _splits_from_distance(
    activity_id: int, rows: list[Any], target: float
) -> dict[str, Any]:
    """Splits cut on the device's own cumulative distance.

    Exact where integrating pace is not: the boundary is where the watch says
    the kilometre fell, not where the arithmetic thinks it should have.
    """
    splits: list[dict[str, Any]] = []
    start_ts: datetime | None = None
    start_distance = 0.0
    hr_sum, hr_n, climb = 0.0, 0, 0.0
    previous_alt: float | None = None
    last_ts: datetime | None = None
    last_distance = 0.0

    for row in rows:
        distance = row["distance_m"]
        if not isinstance(distance, (int, float)):
            continue
        try:
            stamp = datetime.fromisoformat(str(row["timestamp"]))
        except ValueError:
            continue
        if start_ts is None:
            start_ts, start_distance = stamp, float(distance)
        if row["hr"] is not None:
            hr_sum += float(row["hr"])
            hr_n += 1
        altitude = row["altitude_m"]
        if isinstance(altitude, (int, float)):
            if previous_alt is not None and altitude > previous_alt:
                climb += altitude - previous_alt
            previous_alt = float(altitude)
        last_ts, last_distance = stamp, float(distance)
        while last_distance - start_distance >= target:
            duration = (stamp - start_ts).total_seconds()
            splits.append(
                {
                    "split_index": len(splits) + 1,
                    "distance_m": target,
                    "duration_s": duration,
                    "avg_hr": round(hr_sum / hr_n) if hr_n else None,
                    "avg_pace_s_per_km": duration / (target / 1000.0),
                    "elevation_gain_m": climb,
                }
            )
            start_ts, start_distance = stamp, start_distance + target
            hr_sum, hr_n, climb = 0.0, 0, 0.0

    if start_ts is not None and last_ts is not None:
        remainder = last_distance - start_distance
        duration = (last_ts - start_ts).total_seconds()
        if remainder > 0 and duration > 0:
            splits.append(
                {
                    "split_index": len(splits) + 1,
                    "distance_m": remainder,
                    "duration_s": duration,
                    "avg_hr": round(hr_sum / hr_n) if hr_n else None,
                    "avg_pace_s_per_km": duration / (remainder / 1000.0),
                    "elevation_gain_m": climb,
                }
            )

    return ensure_json_safe(
        {
            "activity_id": activity_id,
            "split_distance_m": target,
            "items": splits,
            "source": "device_distance",
        }
    )
