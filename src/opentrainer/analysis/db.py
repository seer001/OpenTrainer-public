"""SQLite loaders for the analytics layer.

Owns all DB access and the UTC->local date conversion so the metric core stays
pure. Each loader returns a pandas DataFrame; activity loaders add a `local_date`
column (the local calendar day) used for joining and bucketing.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, tzinfo

import pandas as pd

from opentrainer.analysis import constants as C
from opentrainer.analysis import weeks
from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.config import Config
from opentrainer.db import analysis_snapshots as snapshot_repo
from opentrainer.db.preferences import (
    AnalysisPreferences,
    DisplayPreferences,
    parse_preference_json,
)

_ACTIVITY_COLS = """
    id AS activity_id, source, source_activity_id, start_time, end_time, sport, sub_sport,
    duration_s, distance_m, calories, avg_hr, max_hr, min_hr,
    elevation_gain_m, total_descent_m, exercise_load,
    training_effect_aerobic, training_effect_anaerobic, training_load_focus,
    body_battery_delta, avg_cadence_spm, avg_stride_length_m,
    avg_vertical_oscillation_cm, avg_vertical_ratio_pct,
    avg_ground_contact_time_ms, avg_gct_balance_pct,
    avg_running_power_w, np_running_power_w, grade_adjusted_pace_s_per_km,
    intensity_factor, tss, hr_recovery_2min_bpm,
    vo2max_after, recovery_time_h, rpe, feeling
"""
_ANNOTATION_COLS = """
    activity_id, title, notes, activity_type_id, route_name, include_in_vo2max,
    version, created_at, updated_at
"""


def open_connection(cfg: Config) -> sqlite3.Connection:
    """A raw connection whose lifetime the caller owns and must close."""
    return sqlite3.connect(cfg.db_path)


@contextmanager
def connect(cfg: Config) -> Iterator[sqlite3.Connection]:
    """Open, commit on success or roll back on error, and always close.

    `sqlite3.Connection.__exit__` only ends the transaction — it does not close
    the connection. Relying on refcounting to release the handle is invisible on
    POSIX but on Windows an open handle blocks deleting or replacing the file,
    which is how backup verification and upgrade rehearsal fail there.
    """
    conn = open_connection(cfg)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _local_tz() -> tzinfo:
    tz = datetime.now().astimezone().tzinfo
    assert tz is not None
    return tz


def _to_local_date(start_time: pd.Series, tz: tzinfo | None = None) -> pd.Series:
    """Convert ISO UTC timestamps to local calendar `date` objects.

    `start_time` is stored as ISO-8601 with a `+00:00` offset. A run at 22:30
    local on the 7th (stored 14:30Z) must bucket to the 7th locally.
    """
    if start_time.empty:
        return pd.Series([], dtype="object")
    tz = tz or _local_tz()
    return pd.to_datetime(start_time, utc=True).dt.tz_convert(tz).dt.date


def load_activity_annotations(cfg: Config) -> pd.DataFrame:
    """Load local activity annotations while remaining compatible with v11 DBs."""
    columns = [
        "activity_id", "title", "notes", "activity_type_id", "route_name",
        "include_in_vo2max", "version", "created_at", "updated_at",
    ]
    try:
        with connect(cfg) as conn:
            return pd.read_sql(
                f"SELECT {_ANNOTATION_COLS} FROM activity_annotations ORDER BY activity_id",
                conn,
            )
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return pd.DataFrame(columns=columns)


def load_analysis_preferences(cfg: Config) -> AnalysisPreferences:
    """Load validated analysis preferences, defaulting safely on v11/invalid data."""
    try:
        with connect(cfg) as conn:
            row = conn.execute(
                "SELECT value_json FROM app_preferences WHERE key = 'analysis'"
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return AnalysisPreferences()
    if row is None:
        return AnalysisPreferences()
    value, _reasons = parse_preference_json(row[0], AnalysisPreferences)
    return value


def load_week_start(cfg: Config) -> weeks.WeekStart:
    """The athlete's chosen first day of the week, for views that group by week.

    Defaults rather than raises: a view that cannot read a display preference
    should still render, on the convention it has always used.
    """
    try:
        with connect(cfg) as conn:
            row = conn.execute(
                "SELECT value_json FROM app_preferences WHERE key = 'display'"
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return weeks.DEFAULT_WEEK_START
    if row is None:
        return weeks.DEFAULT_WEEK_START
    value, _reasons = parse_preference_json(row[0], DisplayPreferences)
    return weeks.normalize(value.week_start)


def load_daily_notes(cfg: Config) -> pd.DataFrame:
    """Load local subjective notes; never joins or writes Garmin wellness data."""
    try:
        return _load_dated(
            cfg,
            """
            SELECT date, mental_state, fatigue, stress, soreness, note, updated_at
            FROM daily_notes ORDER BY date
            """,
        )
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return pd.DataFrame(
            columns=["date", "mental_state", "fatigue", "stress", "soreness", "note", "updated_at"]
        )


def load_health_events(cfg: Config) -> pd.DataFrame:
    """Load local injury/illness context without interpreting it medically."""
    columns = [
        "id", "event_type", "start_date", "end_date", "severity", "body_part",
        "title", "notes", "created_at", "updated_at",
    ]
    try:
        with connect(cfg) as conn:
            events = pd.read_sql(
                "SELECT " + ", ".join(columns) + " FROM health_events ORDER BY start_date, id",
                conn,
            )
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        return pd.DataFrame(columns=columns)
    for column in ("start_date", "end_date"):
        if not events.empty:
            events[column] = pd.to_datetime(events[column], errors="coerce").dt.date
    return events


def load_activities(cfg: Config) -> pd.DataFrame:
    with connect(cfg) as conn:
        df = pd.read_sql(
            f"SELECT {_ACTIVITY_COLS} FROM activities WHERE excluded = 0", conn
        )
    annotations = load_activity_annotations(cfg)
    if annotations.empty:
        df["include_in_vo2max"] = 1
    else:
        flags = annotations[["activity_id", "include_in_vo2max"]].copy()
        flags["include_in_vo2max"] = (
            pd.to_numeric(flags["include_in_vo2max"], errors="coerce")
            .fillna(1)
            .astype("int64")
        )
        df = df.merge(flags, on="activity_id", how="left", validate="one_to_one")
        df["include_in_vo2max"] = df["include_in_vo2max"].fillna(1).astype("int64")
    df["local_date"] = _to_local_date(df["start_time"])
    return df


def load_runs(cfg: Config) -> pd.DataFrame:
    df = load_activities(cfg)
    return df[df["sport"].isin(C.RUN_SPORTS)].reset_index(drop=True)


def _load_dated(cfg: Config, sql: str) -> pd.DataFrame:
    with connect(cfg) as conn:
        df = pd.read_sql(sql, conn)
    if "date" in df and not df.empty:
        df["date"] = pd.to_datetime(df["date"]).dt.date
    return df


def load_wellness(cfg: Config) -> pd.DataFrame:
    return _load_dated(
        cfg,
        """
        SELECT date, resting_hr, avg_stress, body_battery_high, body_battery_low,
               steps, floors_climbed, calories_active, avg_respiration,
               sleep_score, sleep_duration_s, sleep_deep_s, sleep_light_s,
               sleep_rem_s, sleep_awake_s, sleep_avg_spo2, skin_temp_deviation_c
        FROM daily_wellness ORDER BY date
        """,
    )


def load_hrv(cfg: Config) -> pd.DataFrame:
    return _load_dated(
        cfg,
        """
        SELECT date, status, weekly_avg_ms, last_night_avg_ms, last_night_5min_high_ms
        FROM hrv_nightly ORDER BY date
        """,
    )


def load_training_status(cfg: Config) -> pd.DataFrame:
    return _load_dated(
        cfg,
        """
        SELECT date, training_status, acute_load, chronic_load, load_ratio,
               vo2max_running, vo2max_cycling, lactate_threshold_hr, lt_pace,
               ftp_w, endurance_score, hill_score,
               race_predictor_5k_s, race_predictor_10k_s,
               race_predictor_hm_s, race_predictor_m_s
        FROM training_status_daily ORDER BY date
        """,
    )


def load_lt_estimates(cfg: Config) -> pd.DataFrame:
    return _load_dated(
        cfg,
        """
        SELECT date, activity_id, method, sport,
               lthr_bpm, lt_speed_mps, lt_pace_s_per_km, lt_power_w,
               hrvt1_bpm, hrvt1_pace_s_per_km, hrvt2_bpm, hrvt2_pace_s_per_km,
               alpha1_mean, artifact_pct, quality
        FROM lt_estimates ORDER BY date
        """,
    )


def load_all_hr_zones(cfg: Config) -> pd.DataFrame:
    """All per-activity HR zone rows joined with activity context.

    Returns [activity_id, sport, duration_s, local_date, zone_index, time_s].
    ~5 rows per zoned activity, so the full join stays small.
    """
    with connect(cfg) as conn:
        df = pd.read_sql(
            """
            SELECT z.activity_id, a.sport, a.duration_s, a.start_time,
                   z.zone_index, z.time_s
            FROM activity_zones z
            JOIN activities a ON a.id = z.activity_id
            WHERE z.zone_type = 'hr' AND a.excluded = 0
            ORDER BY a.start_time
            """,
            conn,
        )
    df["local_date"] = _to_local_date(df["start_time"])
    return df.drop(columns=["start_time"])


def load_last_sync(cfg: Config) -> dict:
    """Latest sync_runs row + activity coverage, for the Sync page header."""
    with connect(cfg) as conn:
        row = conn.execute(
            "SELECT started_at, ended_at, mode, status, items_synced, error, notes "
            "FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        n_act, latest = conn.execute(
            "SELECT COUNT(*), MAX(start_time) FROM activities"
        ).fetchone()
        latest_wellness = conn.execute("SELECT MAX(date) FROM daily_wellness").fetchone()[0]
        latest_hrv = conn.execute("SELECT MAX(date) FROM hrv_nightly").fetchone()[0]
        try:
            latest_snapshot = conn.execute(
                "SELECT MAX(date) FROM daily_analysis"
            ).fetchone()[0]
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower():
                raise
            latest_snapshot = None
    last = None
    partial_errors: list[dict[str, object]] = []
    if row is not None:
        last = dict(zip(
            ("started_at", "ended_at", "mode", "status", "items_synced", "error"),
            row[:6],
            strict=True,
        ))
        if row[6]:
            try:
                decoded = json.loads(str(row[6]))
            except json.JSONDecodeError:
                decoded = []
            if isinstance(decoded, list):
                partial_errors = [
                    item
                    for item in decoded
                    if isinstance(item, dict) and item.get("type") == "error"
                ]

    today = datetime.now().astimezone().date()

    def coverage(value: object) -> dict[str, object]:
        if value is None:
            return {"latest_date": None, "age_days": None}
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone()
            latest_date = parsed.date()
        except ValueError:
            try:
                latest_date = datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
            except ValueError:
                return {"latest_date": None, "age_days": None}
        return {
            "latest_date": latest_date.isoformat(),
            "age_days": (today - latest_date).days,
        }

    return {
        "last": last,
        "n_activities": int(n_act),
        "latest_activity": latest,
        "coverage": {
            "activity": coverage(latest),
            "wellness": coverage(latest_wellness),
            "hrv": coverage(latest_hrv),
            "snapshot": coverage(latest_snapshot),
        },
        "partial_errors": partial_errors,
    }


def load_weight(cfg: Config) -> pd.DataFrame:
    return _load_dated(
        cfg,
        """
        SELECT date, weight_kg, body_fat_pct, muscle_mass_kg, body_water_pct,
               bmi, source, note
        FROM weight_log ORDER BY date
        """,
    )


def delete_weight(cfg: Config, day: str) -> bool:
    """Remove one day's body measurement. Returns False when there was none.

    The delete is recorded as a replayable event for the same reason the upsert
    is: the archive, not the database, is the record of what the athlete did.
    """
    with connect(cfg) as conn:
        existing = conn.execute(
            "SELECT 1 FROM weight_log WHERE date = ?", (day,)
        ).fetchone()
        if existing is None:
            return False
        conn.execute("DELETE FROM weight_log WHERE date = ?", (day,))
        record_local_event(
            conn,
            aggregate_type="weight",
            aggregate_key=f"weight:{day}",
            event_type="weight.deleted",
            projection_table="weight_log",
            projection_key={"date": day},
            projection_operation="delete",
            details={"source": "analysis_core"},
        )
        conn.commit()
    return True


def load_races(cfg: Config) -> pd.DataFrame:
    return _load_dated(
        cfg,
        """
        SELECT id, date, distance_m, duration_s, name, placement, field_size,
               activity_id, note
        FROM races ORDER BY date
        """,
    )


# ------------------------------------------------------- per-activity streams (B)
def load_activity_records(cfg: Config, activity_id: int) -> pd.DataFrame:
    with connect(cfg) as conn:
        df = pd.read_sql(
            "SELECT timestamp, hr, pace_s_per_km, power_w, cadence_spm, altitude_m, "
            "lat, lon, temperature_c FROM activity_records "
            "WHERE activity_id = ? ORDER BY timestamp",
            conn,
            params=(activity_id,),
        )
    if not df.empty:
        df["t"] = pd.to_datetime(df["timestamp"], utc=True)
        df["elapsed_s"] = (df["t"] - df["t"].iloc[0]).dt.total_seconds()
    return df


def load_activity_rr(cfg: Config, activity_id: int) -> pd.DataFrame:
    with connect(cfg) as conn:
        return pd.read_sql(
            "SELECT seq, rr_ms FROM activity_rr WHERE activity_id = ? ORDER BY seq",
            conn,
            params=(activity_id,),
        )


def load_activity_laps(cfg: Config, activity_id: int) -> pd.DataFrame:
    with connect(cfg) as conn:
        return pd.read_sql(
            "SELECT lap_index, duration_s, distance_m, avg_hr, avg_pace_s_per_km, "
            "avg_power_w FROM activity_laps WHERE activity_id = ? ORDER BY lap_index",
            conn,
            params=(activity_id,),
        )


def load_activity_zones(cfg: Config, activity_id: int) -> pd.DataFrame:
    with connect(cfg) as conn:
        return pd.read_sql(
            "SELECT zone_type, zone_index, time_s, low_bound, high_bound "
            "FROM activity_zones WHERE activity_id = ? ORDER BY zone_type, zone_index",
            conn,
            params=(activity_id,),
        )


def load_activity_summary(cfg: Config, activity_id: int) -> dict | None:
    """Full activities row as a dict (raw_json stripped) for the detail page.

    Returns every column, including ones the analytics bundle's _ACTIVITY_COLS
    omits (aerobic_te_label, weather_temp_c, …). None when no such activity.
    """
    with connect(cfg) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()
    if row is None:
        return None
    d = dict(row)
    d.pop("raw_json", None)
    return d


def activities_with_streams(cfg: Config) -> pd.DataFrame:
    """id + label fields for activities that have stream data (for the detail picker)."""
    with connect(cfg) as conn:
        return pd.read_sql(
            """
            SELECT a.id AS activity_id, a.source, a.source_activity_id, a.start_time,
                   a.sport, a.distance_m, a.duration_s
            FROM activities a
            WHERE a.excluded = 0
              AND EXISTS (SELECT 1 FROM activity_records r WHERE r.activity_id = a.id)
            ORDER BY a.start_time DESC
            """,
            conn,
        )


# ----------------------------------------------------------------- manual writes
# The only write path in the analytics layer. Each opens its own connection and
# commits, so callers observe the change without a shared session.
def upsert_weight(cfg: Config, row: dict) -> None:
    cols = [
        "date", "weight_kg", "body_fat_pct", "muscle_mass_kg",
        "body_water_pct", "bmi", "source", "note",
    ]
    vals = [row.get(c) for c in cols]
    with connect(cfg) as conn:
        conn.execute(
            f"INSERT OR REPLACE INTO weight_log ({', '.join(cols)}) "
            f"VALUES ({', '.join('?' * len(cols))})",
            vals,
        )
        stored = conn.execute(
            "SELECT " + ", ".join(cols) + " FROM weight_log WHERE date = ?",
            (row.get("date"),),
        ).fetchone()
        assert stored is not None
        record_local_event(
            conn,
            aggregate_type="weight",
            aggregate_key=f"weight:{row['date']}",
            event_type="weight.upserted",
            projection_table="weight_log",
            projection_key={"date": str(row["date"])},
            projection_values=dict(zip(cols[1:], stored[1:], strict=True)),
            details={"source": "analysis_core"},
        )
        conn.commit()


def upsert_daily_note(cfg: Config, row: dict) -> bool:
    """Write only the local ``daily_notes`` table, preserving source wellness."""
    cols = ["date", "mental_state", "fatigue", "stress", "soreness", "note", "updated_at"]
    with connect(cfg) as conn:
        existing = conn.execute(
            "SELECT mental_state, fatigue, stress, soreness, note "
            "FROM daily_notes WHERE date = ?",
            (row.get("date"),),
        ).fetchone()
        desired = tuple(row.get(column) for column in cols[1:-1])
        if existing is not None and tuple(existing) == desired:
            return False
        vals = [row.get(c) for c in cols[:-1]]
        vals.append(row.get("updated_at") or datetime.now().astimezone().isoformat())
        conn.execute(
            f"INSERT OR REPLACE INTO daily_notes ({', '.join(cols)}) "
            f"VALUES ({', '.join('?' * len(cols))})",
            vals,
        )
        stored = conn.execute(
            "SELECT " + ", ".join(cols) + " FROM daily_notes WHERE date = ?",
            (row.get("date"),),
        ).fetchone()
        assert stored is not None
        record_local_event(
            conn,
            aggregate_type="daily_note",
            aggregate_key=f"daily_note:{row['date']}",
            event_type="daily_note.created" if existing is None else "daily_note.updated",
            projection_table="daily_notes",
            projection_key={"date": str(row["date"])},
            projection_values=dict(zip(cols[1:], stored[1:], strict=True)),
            details={"source": "analysis_core"},
        )
        snapshot_repo.mark_invalidated(
            conn,
            scope="daily",
            from_date=str(row["date"]),
            reason="daily_note_changed",
        )
        conn.commit()
    return True


def insert_health_event(cfg: Config, row: dict) -> int:
    """Insert a local injury/illness event and return its identifier."""
    now = datetime.now().astimezone().isoformat()
    cols = [
        "event_type", "start_date", "end_date", "severity", "body_part",
        "title", "notes", "created_at", "updated_at",
    ]
    vals = [row.get(c) for c in cols]
    vals[-2] = vals[-2] or now
    vals[-1] = vals[-1] or now
    with connect(cfg) as conn:
        cur = conn.execute(
            f"INSERT INTO health_events ({', '.join(cols)}) "
            f"VALUES ({', '.join('?' * len(cols))})",
            vals,
        )
        assert cur.lastrowid is not None
        event_id = int(cur.lastrowid)
        record_local_event(
            conn,
            aggregate_type="health_event",
            aggregate_key=f"health_event:{event_id}",
            event_type="health_event.created",
            projection_table="health_events",
            projection_key={"id": event_id},
            projection_values=dict(zip(cols, vals, strict=True)),
            details={"source": "analysis_core"},
        )
        snapshot_repo.mark_invalidated(
            conn,
            scope="daily",
            from_date=str(row["start_date"]),
            reason="health_event_changed",
        )
        conn.commit()
        return event_id


def insert_race(cfg: Config, row: dict) -> int:
    cols = [
        "date", "distance_m", "duration_s", "name", "placement",
        "field_size", "activity_id", "note",
    ]
    vals = [row.get(c) for c in cols]
    with connect(cfg) as conn:
        cur = conn.execute(
            f"INSERT INTO races ({', '.join(cols)}) "
            f"VALUES ({', '.join('?' * len(cols))})",
            vals,
        )
        assert cur.lastrowid is not None
        race_id = int(cur.lastrowid)
        record_local_event(
            conn,
            aggregate_type="race",
            aggregate_key=f"race:{race_id}",
            event_type="race.created",
            projection_table="races",
            projection_key={"id": race_id},
            projection_values=dict(zip(cols, vals, strict=True)),
            details={"source": "analysis_core"},
        )
        conn.commit()
        return race_id


def delete_race(cfg: Config, race_id: int) -> None:
    with connect(cfg) as conn:
        current = conn.execute(
            "SELECT date, name FROM races WHERE id = ?", (race_id,)
        ).fetchone()
        cursor = conn.execute("DELETE FROM races WHERE id = ?", (race_id,))
        if cursor.rowcount:
            record_local_event(
                conn,
                aggregate_type="race",
                aggregate_key=f"race:{race_id}",
                event_type="race.deleted",
                projection_table="races",
                projection_key={"id": race_id},
                projection_operation="delete",
                details={
                    "date": current[0] if current else None,
                    "name": current[1] if current else None,
                },
            )
        conn.commit()


def set_activity_subjective(
    cfg: Config, activity_id: int, rpe: int | None, feeling: int | None
) -> None:
    with connect(cfg) as conn:
        current = conn.execute(
            "SELECT rpe, feeling FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()
        if current is None or tuple(current) == (rpe, feeling):
            return
        cursor = conn.execute(
            "UPDATE activities SET rpe = ?, feeling = ? WHERE id = ?",
            (rpe, feeling, activity_id),
        )
        if cursor.rowcount:
            record_local_event(
                conn,
                aggregate_type="activity_annotation",
                aggregate_key=f"activity:{activity_id}",
                event_type="activity.subjective_updated",
                projection_table="activities",
                projection_key={"id": activity_id},
                projection_values={"rpe": rpe, "feeling": feeling},
                details={"source": "analysis_core"},
            )
        conn.commit()
