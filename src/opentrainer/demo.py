"""Deterministic synthetic dataset so the app can be explored without a Garmin account.

Every value here is generated from a seeded PRNG. Nothing in this module reads a
real account, a real device, or a real archive: a demo database is explicitly
*not* evidence about any person. That matters twice over — it keeps published
screenshots free of health data, and it keeps the fixture reproducible, so the
same seed always yields the same charts.

The generated athlete follows a plausible 3-build/1-recovery mesocycle with a
slow aerobic trend, two race efforts, and seasonal weather. It is shaped to
exercise every panel (load, fitness, running form, thresholds, cycling,
recovery, statistics), not to be physiologically authoritative.
"""

from __future__ import annotations

import json
import math
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from random import Random

DEMO_MARKER_KEY = "demo_dataset"
DEMO_SEED = 20260825
DEFAULT_DAYS = 540


class DemoDataError(RuntimeError):
    """Refuse to generate demo data over something that is not demo data."""


@dataclass(frozen=True)
class DemoSummary:
    days: int
    activities: int
    wellness_days: int
    from_date: date
    to_date: date


# (sport, sub_sport, weekday weight) — running-led, with cross-training.
_SESSION_PLAN = (
    ("running", "road", "easy"),
    ("cycling", "road", "endurance"),
    ("running", "road", "interval"),
    ("running", "trail", "easy"),
    ("cycling", "road", "threshold"),
    ("running", "road", "long"),
    ("hiking", "generic", "easy"),
)

_EFFORT_SHAPE = {
    # label -> (duration minutes, HR fraction of max, distance factor)
    "easy": (52, 0.70, 1.0),
    "endurance": (78, 0.68, 1.0),
    "interval": (46, 0.84, 0.95),
    "threshold": (58, 0.82, 0.98),
    "long": (104, 0.73, 1.05),
}

_MAX_HR = 188
_BASE_RESTING_HR = 49


def _iso(value: datetime) -> str:
    """Activity timestamps are stored in UTC; see `manual_activities._iso`."""
    return value.astimezone(UTC).isoformat()


def _season(day: date) -> float:
    """-1 in midwinter, +1 in midsummer; drives weather and easy-pace drift."""
    return math.sin((day.timetuple().tm_yday / 365.25) * 2 * math.pi - math.pi / 2)


def _fitness_curve(index: int, total: int) -> float:
    """0..1 aerobic progression: fast early gains flattening into a plateau."""
    return 1 - math.exp(-3.0 * (index + 1) / max(total, 1))


def existing_activity_count(db_path) -> int:
    with closing(sqlite3.connect(db_path)) as conn, conn:
        return int(conn.execute("SELECT count(*) FROM activities").fetchone()[0])


def is_demo_database(db_path) -> bool:
    with closing(sqlite3.connect(db_path)) as conn, conn:
        row = conn.execute(
            "SELECT value_json FROM app_preferences WHERE key = ?", (DEMO_MARKER_KEY,)
        ).fetchone()
    return row is not None


def generate(
    db_path,
    *,
    as_of: date | None = None,
    days: int = DEFAULT_DAYS,
    seed: int = DEMO_SEED,
) -> DemoSummary:
    """Populate `db_path` with a synthetic athlete. The DB must already be migrated."""

    if days < 14:
        raise DemoDataError("a demo dataset needs at least 14 days to show any trend")
    to_date = as_of or datetime.now().astimezone().date()
    from_date = to_date - timedelta(days=days - 1)
    rng = Random(seed)

    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        _clear(conn)
        activities = _write_activities(conn, rng, from_date, to_date)
        _write_wellness(conn, rng, from_date, to_date, activities)
        _write_thresholds(conn, rng, from_date, to_date)
        _write_personal_records(conn, activities)
        _mark_demo(conn, from_date, to_date, seed)
        conn.commit()

    return DemoSummary(
        days=days,
        activities=len(activities),
        wellness_days=days,
        from_date=from_date,
        to_date=to_date,
    )


def _clear(conn: sqlite3.Connection) -> None:
    """Remove projections this generator owns. ON DELETE CASCADE covers children."""
    for table in (
        "activity_analysis",
        "daily_analysis",
        "analysis_invalidations",
        "personal_records",
        "lt_estimates",
        "hrv_nightly",
        "daily_wellness",
        "activities",
    ):
        conn.execute(f"DELETE FROM {table}")
    # analysis_state is a migration-owned singleton, not a projection: reset the
    # revision counters in place rather than deleting the row a rebuild requires.
    conn.execute(
        """
        UPDATE analysis_state
        SET source_revision = 0, built_revision = 0, last_built_as_of = NULL
        WHERE id = 1
        """
    )


def _write_activities(
    conn: sqlite3.Connection, rng: Random, from_date: date, to_date: date
) -> list[dict]:
    total_days = (to_date - from_date).days + 1
    total_weeks = max(1, total_days // 7)
    rows: list[dict] = []
    activity_id = 0

    for offset in range(total_days):
        day = from_date + timedelta(days=offset)
        week_index = offset // 7
        # 3 build weeks then 1 recovery week.
        recovery_week = week_index % 4 == 3
        fitness = _fitness_curve(week_index, total_weeks)
        sport, sub_sport, effort = _SESSION_PLAN[day.weekday()]

        # Rest days: every recovery week drops the midweek interval and the hike.
        if recovery_week and day.weekday() in (2, 6):
            continue
        if not recovery_week and day.weekday() == 6 and rng.random() < 0.45:
            continue

        minutes, hr_fraction, distance_factor = _EFFORT_SHAPE[effort]
        if recovery_week:
            minutes = int(minutes * 0.72)
            hr_fraction -= 0.03

        jitter = rng.uniform(0.9, 1.1)
        duration_s = round(minutes * 60 * jitter)
        avg_hr = round(_MAX_HR * hr_fraction + rng.uniform(-4, 4))
        max_hr = min(_MAX_HR, avg_hr + round(rng.uniform(10, 24)))

        activity_id += 1
        start = datetime.combine(day, time(hour=6 if day.weekday() < 5 else 8))
        row = {
            "id": activity_id,
            # Demo rows identify as their own provider: synthetic data must
            # never be mistaken for a real Garmin or Strava record.
            "source": "demo",
            "source_activity_id": str(900_000 + activity_id),
            "start_time": _iso(start),
            "end_time": _iso(start + timedelta(seconds=duration_s)),
            "sport": sport,
            "sub_sport": sub_sport,
            "duration_s": float(duration_s),
            "calories": round(duration_s / 60 * rng.uniform(9.5, 12.5)),
            "avg_hr": avg_hr,
            "max_hr": max_hr,
            "min_hr": avg_hr - round(rng.uniform(18, 30)),
            "weather_temp_c": round(17 + 9 * _season(day) + rng.uniform(-3, 3), 1),
            "weather_humidity_pct": round(rng.uniform(52, 88), 1),
            "excluded": 0,
        }
        _apply_sport_metrics(row, rng, sport, effort, fitness, duration_s, distance_factor)
        rows.append(row)

    columns = sorted({key for row in rows for key in row})
    placeholders = ", ".join("?" for _ in columns)
    conn.executemany(
        f"INSERT INTO activities ({', '.join(columns)}) VALUES ({placeholders})",
        [tuple(row.get(column) for column in columns) for row in rows],
    )
    _write_laps_zones_coverage(conn, rng, rows)
    return rows


def _apply_sport_metrics(
    row: dict,
    rng: Random,
    sport: str,
    effort: str,
    fitness: float,
    duration_s: int,
    distance_factor: float,
) -> None:
    if sport == "running":
        # Easy pace improves from ~6:05/km to ~5:20/km across the block.
        pace = 365 - 45 * fitness
        if effort == "interval":
            pace -= 55
        elif effort == "long":
            pace += 18
        elif effort == "trail" or row["sub_sport"] == "trail":
            pace += 70
        pace += rng.uniform(-9, 9)
        # pace is seconds per kilometre, so duration/pace is kilometres.
        distance = duration_s / pace * 1000 * distance_factor
        row.update(
            distance_m=round(distance, 1),
            elevation_gain_m=round(distance / 1000 * rng.uniform(4, 18), 1),
            avg_cadence_spm=round(168 + 8 * fitness + rng.uniform(-3, 3), 1),
            avg_stride_length_m=round(1.02 + 0.16 * fitness + rng.uniform(-0.04, 0.04), 3),
            avg_vertical_oscillation_cm=round(8.6 - 0.9 * fitness + rng.uniform(-0.3, 0.3), 2),
            avg_vertical_ratio_pct=round(7.9 - 0.7 * fitness + rng.uniform(-0.2, 0.2), 2),
            avg_ground_contact_time_ms=round(258 - 22 * fitness + rng.uniform(-7, 7), 1),
            avg_gct_balance_pct=round(49.6 + rng.uniform(-0.9, 0.9), 2),
            avg_running_power_w=round(248 + 34 * fitness + rng.uniform(-12, 12), 1),
            grade_adjusted_pace_s_per_km=round(pace - rng.uniform(0, 6), 1),
            exercise_load=round(duration_s / 60 * rng.uniform(1.5, 2.4), 1),
            training_effect_aerobic=round(rng.uniform(2.4, 4.3), 1),
        )
    elif sport == "cycling":
        ftp = 205 + 26 * fitness
        power = ftp * (0.94 if effort == "threshold" else 0.68) + rng.uniform(-9, 9)
        normalized = power * rng.uniform(1.02, 1.09)
        intensity = normalized / ftp
        row.update(
            distance_m=round(duration_s * rng.uniform(6.9, 8.4), 1),
            elevation_gain_m=round(duration_s / 60 * rng.uniform(3, 11), 1),
            avg_power_w=round(power, 1),
            np_power_w=round(normalized, 1),
            ftp_at_activity=round(ftp, 1),
            intensity_factor=round(intensity, 3),
            tss=round(duration_s / 3600 * intensity**2 * 100, 1),
            left_right_balance_pct=round(50 + rng.uniform(-1.6, 1.6), 2),
            exercise_load=round(duration_s / 60 * rng.uniform(1.2, 2.0), 1),
            training_effect_aerobic=round(rng.uniform(2.1, 3.8), 1),
        )
    else:  # hiking
        row.update(
            distance_m=round(duration_s * rng.uniform(1.1, 1.5), 1),
            elevation_gain_m=round(duration_s / 60 * rng.uniform(8, 20), 1),
            exercise_load=round(duration_s / 60 * rng.uniform(0.7, 1.2), 1),
            training_effect_aerobic=round(rng.uniform(1.6, 2.9), 1),
        )
    row["total_descent_m"] = round((row.get("elevation_gain_m") or 0) * rng.uniform(0.9, 1.1), 1)


def _write_laps_zones_coverage(conn: sqlite3.Connection, rng: Random, rows: list[dict]) -> None:
    laps: list[tuple] = []
    zones: list[tuple] = []
    coverage: list[tuple] = []
    checked = _iso(datetime.now())

    for row in rows:
        activity_id = row["id"]
        distance = row.get("distance_m") or 0.0
        duration = row["duration_s"]
        lap_count = max(1, min(12, int(distance // 1000)))
        for lap_index in range(lap_count):
            share = 1 / lap_count
            laps.append(
                (
                    activity_id,
                    lap_index,
                    round(duration * share, 1),
                    round(distance * share, 1),
                    row["avg_hr"] + round(rng.uniform(-6, 6)),
                    round(duration * share / max(distance * share / 1000, 0.001), 1),
                    row.get("avg_power_w"),
                    "demo",
                    f"demo-{activity_id}-{lap_index}",
                    "lap",
                    "ok",
                    1,
                )
            )
        # Five HR zones whose times sum to the session duration.
        weights = [rng.uniform(0.5, 1.5) for _ in range(5)]
        if row.get("avg_hr", 0) > _MAX_HR * 0.8:
            weights[3] *= 3.0
            weights[4] *= 2.0
        else:
            weights[0] *= 2.5
            weights[1] *= 2.0
        total_weight = sum(weights)
        for zone_index, weight in enumerate(weights, start=1):
            zones.append(
                (
                    activity_id,
                    "hr",
                    zone_index,
                    round(duration * weight / total_weight, 1),
                    round(_MAX_HR * (0.5 + 0.1 * (zone_index - 1))),
                    round(_MAX_HR * (0.6 + 0.1 * (zone_index - 1))),
                )
            )
        for domain, count in (("laps", lap_count), ("zones", 5), ("records", 0)):
            coverage.append(
                (
                    activity_id,
                    domain,
                    "complete" if count else "not_provided",
                    "demo",
                    count,
                    checked,
                    checked if count else None,
                )
            )

    conn.executemany(
        """
        INSERT INTO activity_laps (
            activity_id, lap_index, duration_s, distance_m, avg_hr,
            avg_pace_s_per_km, avg_power_w, source, source_lap_key,
            lap_kind, quality_flag, is_canonical
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        laps,
    )
    conn.executemany(
        """
        INSERT INTO activity_zones (
            activity_id, zone_type, zone_index, time_s, low_bound, high_bound
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        zones,
    )
    conn.executemany(
        """
        INSERT INTO activity_data_coverage (
            activity_id, domain, state, source, item_count, checked_at, last_success_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        coverage,
    )


def _write_wellness(
    conn: sqlite3.Connection,
    rng: Random,
    from_date: date,
    to_date: date,
    activities: list[dict],
) -> None:
    load_by_day: dict[str, float] = {}
    for row in activities:
        key = row["start_time"][:10]
        load_by_day[key] = load_by_day.get(key, 0.0) + (row.get("exercise_load") or 0.0)

    total_days = (to_date - from_date).days + 1
    wellness: list[tuple] = []
    hrv: list[tuple] = []

    for offset in range(total_days):
        day = from_date + timedelta(days=offset)
        key = day.isoformat()
        fitness = _fitness_curve(offset // 7, max(1, total_days // 7))
        yesterday_load = load_by_day.get((day - timedelta(days=1)).isoformat(), 0.0)

        # Resting HR falls with fitness and rises the morning after a hard day.
        resting = _BASE_RESTING_HR - 5 * fitness + yesterday_load / 90 + rng.uniform(-1.5, 1.5)
        sleep_total = rng.uniform(6.2, 8.4) * 3600 - yesterday_load * 2
        deep = sleep_total * rng.uniform(0.14, 0.21)
        sleep_score = 74 + 12 * fitness - yesterday_load / 22 + rng.uniform(-7, 7)
        rem = sleep_total * rng.uniform(0.17, 0.24)
        awake = sleep_total * rng.uniform(0.03, 0.07)
        wellness.append(
            (
                key,
                round(resting),
                _MAX_HR - round(rng.uniform(0, 14)),
                round(resting - rng.uniform(3, 8)),
                round(24 + yesterday_load / 12 + rng.uniform(-5, 9), 1),
                round(rng.uniform(78, 98)),
                round(rng.uniform(12, 34)),
                round(rng.uniform(6500, 15500)),
                round(rng.uniform(2, 22)),
                round(rng.uniform(5200, 13800), 1),
                round(rng.uniform(430, 1250), 1),
                round(rng.uniform(1520, 1660), 1),
                round(rng.uniform(12.5, 16.5), 1),
                round(min(96, max(48, sleep_score))),
                round(sleep_total, 1),
                round(deep, 1),
                round(sleep_total - deep - rem - awake, 1),
                round(rem, 1),
                round(awake, 1),
                round(rng.uniform(94.5, 98.0), 1),
                round(rng.uniform(-0.6, 0.6), 1),
            )
        )
        nightly = 42 + 16 * fitness - yesterday_load / 30 + rng.uniform(-4, 4)
        hrv.append(
            (
                key,
                "balanced" if nightly > 40 else "low",
                round(nightly + rng.uniform(-2, 2), 1),
                round(nightly, 1),
                round(nightly * rng.uniform(1.15, 1.4), 1),
            )
        )

    conn.executemany(
        """
        INSERT INTO daily_wellness (
            date, resting_hr, max_hr, min_hr, avg_stress, body_battery_high,
            body_battery_low, steps, floors_climbed, distance_m, calories_active,
            calories_bmr, avg_respiration, sleep_score, sleep_duration_s,
            sleep_deep_s, sleep_light_s, sleep_rem_s, sleep_awake_s,
            sleep_avg_spo2, skin_temp_deviation_c
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        wellness,
    )
    conn.executemany(
        """
        INSERT INTO hrv_nightly (
            date, status, weekly_avg_ms, last_night_avg_ms, last_night_5min_high_ms
        ) VALUES (?, ?, ?, ?, ?)
        """,
        hrv,
    )


def _write_thresholds(
    conn: sqlite3.Connection, rng: Random, from_date: date, to_date: date
) -> None:
    """One Garmin-style snapshot a month, so the thresholds page has a trend."""
    total_days = (to_date - from_date).days + 1
    rows: list[tuple] = []
    day = from_date
    while day <= to_date:
        fitness = _fitness_curve((day - from_date).days // 7, max(1, total_days // 7))
        lt_pace = 268 - 24 * fitness + rng.uniform(-3, 3)
        rows.append(
            (
                day.isoformat(),
                None,
                "garmin",
                "running",
                round(_MAX_HR * 0.885 + rng.uniform(-2, 2), 1),
                round(1000 / lt_pace, 4),
                round(lt_pace, 1),
                round(205 + 26 * fitness, 1),
                "ok",
            )
        )
        day += timedelta(days=28)

    conn.executemany(
        """
        INSERT INTO lt_estimates (
            date, activity_id, method, sport, lthr_bpm, lt_speed_mps,
            lt_pace_s_per_km, lt_power_w, quality
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def _write_personal_records(conn: sqlite3.Connection, activities: list[dict]) -> None:
    """Derive PRs from the generated runs so records agree with the activity list."""
    runs = [row for row in activities if row["sport"] == "running" and row.get("distance_m")]
    if not runs:
        return

    records: list[tuple] = []
    for pr_type, minimum in (("5k", 5000), ("10k", 10000), ("longest_run", 0)):
        eligible = [row for row in runs if (row.get("distance_m") or 0) >= minimum]
        if not eligible:
            continue
        if pr_type == "longest_run":
            best = max(eligible, key=lambda row: row["distance_m"])
            value, unit = best["distance_m"], "m"
        else:
            best = min(eligible, key=lambda row: row["duration_s"] / row["distance_m"])
            value = best["duration_s"] / best["distance_m"] * minimum
            unit = "s"
        records.append(
            (
                len(records) + 1,
                pr_type,
                round(value, 1),
                unit,
                best["start_time"],
                best["id"],
            )
        )

    conn.executemany(
        """
        INSERT INTO personal_records (garmin_pr_id, type, value, unit, achieved_at, activity_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        records,
    )


def _mark_demo(conn: sqlite3.Connection, from_date: date, to_date: date, seed: int) -> None:
    conn.execute(
        """
        INSERT INTO app_preferences (key, value_json, schema_version, updated_at)
        VALUES (?, ?, 1, ?)
        ON CONFLICT(key) DO UPDATE SET
            value_json = excluded.value_json,
            updated_at = excluded.updated_at
        """,
        (
            DEMO_MARKER_KEY,
            json.dumps(
                {
                    "synthetic": True,
                    "seed": seed,
                    "from": from_date.isoformat(),
                    "to": to_date.isoformat(),
                },
                sort_keys=True,
            ),
            _iso(datetime.now()),
        ),
    )


def create_training_plan(config, *, as_of: date | None = None) -> int | None:
    """Generate and activate one plan so the Planning workflow has something to show.

    Runs after the analysis rebuild because the generator reads CTL and VDOT from
    the freshly built snapshots. Returns the plan id, or None when the planner
    declines (for example when there is not enough fitness history yet).
    """
    from opentrainer.api.schemas.planning import PlanningDraftRequest
    from opentrainer.api.services.planning import activate_plan, create_draft_plan

    today = as_of or datetime.now().astimezone().date()
    # A 14-week half-marathon build starting four weeks ago: far enough in for the
    # phase, adherence and readiness panels to have content, with the race ahead.
    payload = PlanningDraftRequest(
        discipline="road_run",
        event_type="hm",
        start_date=today - timedelta(weeks=4),
        race_date=today + timedelta(weeks=10),
        weekly_hours=6.5,
        periodization_mode="hybrid",
    )
    created = create_draft_plan(config, payload)
    plan_id = int(created["plan_id"])
    activate_plan(config, plan_id)
    return plan_id
