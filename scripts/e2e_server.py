"""Start a disposable, seeded FastAPI server for browser integration tests."""

from __future__ import annotations

import argparse
import asyncio
import shutil
import sqlite3
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from datetime import date, datetime, time, timedelta
from pathlib import Path

import uvicorn
from starlette.types import ASGIApp, Receive, Scope, Send

from opentrainer.analysis.constants import CURRENT_ALGORITHM_VERSION
from opentrainer.api.app import create_app
from opentrainer.api.security import is_loopback_bind_address
from opentrainer.config import load_config
from opentrainer.db.migrate import apply_migrations


class _E2ERequestResetGate:
    """Writer-preferring gate for disposable DB requests and destructive reset."""

    def __init__(self) -> None:
        self._condition = asyncio.Condition()
        self._active_requests = 0
        self._waiting_resets = 0
        self._resetting = False

    @asynccontextmanager
    async def request(self) -> AsyncIterator[None]:
        async with self._condition:
            await self._condition.wait_for(
                lambda: not self._resetting and self._waiting_resets == 0
            )
            self._active_requests += 1
        try:
            yield
        finally:
            async with self._condition:
                self._active_requests -= 1
                if self._active_requests == 0:
                    self._condition.notify_all()

    @asynccontextmanager
    async def reset(self) -> AsyncIterator[None]:
        async with self._condition:
            self._waiting_resets += 1
            try:
                await self._condition.wait_for(
                    lambda: not self._resetting and self._active_requests == 0
                )
            except asyncio.CancelledError:
                self._waiting_resets -= 1
                self._condition.notify_all()
                raise
            self._waiting_resets -= 1
            self._resetting = True
        try:
            yield
        finally:
            async with self._condition:
                self._resetting = False
                self._condition.notify_all()


class _SerializedE2EApp:
    """ASGI wrapper that holds the gate through the complete response stream."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app
        self._gate = _E2ERequestResetGate()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        path = scope.get("path", "")
        if path == "/__e2e__/reset":
            async with self._gate.reset():
                await self._app(scope, receive, send)
            return
        if path == "/api" or path.startswith("/api/"):
            async with self._gate.request():
                await self._app(scope, receive, send)
            return
        await self._app(scope, receive, send)


def _local_datetime(day: date, hour: int, minute: int = 0) -> str:
    local_zone = datetime.now().astimezone().tzinfo
    return datetime.combine(day, time(hour, minute), tzinfo=local_zone).isoformat()


def _seed_database(db_path: Path) -> None:
    today = datetime.now().astimezone().date()
    now = datetime.now().astimezone().isoformat()
    activities = [
        (1, 9001, today, 3600, 12000, 72, "E2E Long Run"),
        (2, 9002, today - timedelta(days=1), 1800, 5000, 42, "E2E Recovery Run"),
        (3, 9003, today - timedelta(days=3), 2700, 8000, 58, "E2E Tempo"),
    ]
    # closing(), not just `with`: the latter only commits, and _reset_database
    # rmtree()s this directory on the next reset. Windows refuses to delete a
    # file that still has an open handle.
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.executemany(
            """
            INSERT INTO activities (
                id, source, source_activity_id, start_time, end_time, sport, sub_sport,
                duration_s, distance_m, calories, avg_hr, max_hr, exercise_load, excluded
            ) VALUES (?, 'e2e', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            [
                (
                    activity_id,
                    str(garmin_id),
                    _local_datetime(day, 7),
                    _local_datetime(day, 7) if duration_s == 0 else _local_datetime(day, 8),
                    "running",
                    "road",
                    duration_s,
                    distance_m,
                    500,
                    145,
                    170,
                    load,
                )
                for activity_id, garmin_id, day, duration_s, distance_m, load, _title in activities
            ],
        )
        conn.executemany(
            """
            UPDATE activities
            SET avg_cadence_spm = ?,
                avg_stride_length_m = ?,
                avg_vertical_oscillation_cm = ?,
                avg_vertical_ratio_pct = ?,
                avg_ground_contact_time_ms = ?,
                avg_gct_balance_pct = ?,
                avg_running_power_w = ?,
                grade_adjusted_pace_s_per_km = ?
            WHERE id = ?
            """,
            [
                (176, 1.18, 8.3, 7.1, 246, 50.2, 278, 302, 1),
                (174, 1.12, 8.6, 7.4, 252, 50.4, 255, 326, 2),
                (180, 1.24, 8.0, 6.8, 238, 50.1, 305, 286, 3),
            ],
        )
        conn.execute(
            """
            INSERT INTO activities (
                id, source, source_activity_id, start_time, end_time, sport, sub_sport,
                duration_s, distance_m, calories, avg_hr, max_hr, exercise_load,
                tss, intensity_factor, excluded
            ) VALUES (?, 'e2e', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                4,
                "9004",
                _local_datetime(today - timedelta(days=2), 18),
                _local_datetime(today - timedelta(days=2), 19),
                "cycling",
                "road",
                3600,
                26000,
                620,
                138,
                164,
                66,
                82,
                0.82,
            ),
        )
        conn.execute(
            """
            INSERT INTO activity_types (id, name, sport, color, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (1, "Long run", "running", "#22c55e", now),
        )
        conn.executemany(
            """
            INSERT INTO activity_annotations (
                activity_id, title, notes, activity_type_id, route_name,
                include_in_vo2max, version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 1, 1, ?, ?)
            """,
            [
                (activity_id, title, "seeded browser test", 1, "Local loop", now, now)
                for activity_id, _garmin_id, _day, _duration, _distance, _load, title in activities
            ],
        )
        conn.execute(
            """
            INSERT INTO activity_annotations (
                activity_id, title, notes, activity_type_id, route_name,
                include_in_vo2max, version, created_at, updated_at
            ) VALUES (?, ?, ?, NULL, ?, 1, 1, ?, ?)
            """,
            (4, "E2E Endurance Ride", "seeded browser test", "Riverside", now, now),
        )
        conn.execute(
            "INSERT INTO tags (id, name, color, created_at) VALUES (?, ?, ?, ?)",
            (1, "quality", "#f59e0b", now),
        )
        conn.execute(
            "INSERT INTO activity_tags (activity_id, tag_id) VALUES (?, ?)",
            (1, 1),
        )
        conn.execute(
            """
            INSERT INTO equipment_categories (id, name, selection_mode, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (1, "Running shoes", "single", now),
        )
        conn.execute(
            """
            INSERT INTO equipment_items (
                id, category_id, name, brand, initial_distance_m, max_distance_m,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (1, 1, "E2E Trainer", "Test Brand", 1000, 800000, now, now),
        )
        conn.execute(
            "INSERT INTO activity_equipment (activity_id, equipment_id) VALUES (?, ?)",
            (1, 1),
        )
        conn.executemany(
            """
            INSERT INTO activity_analysis (
                activity_id, trimp, trimp_method, effective_vo2max,
                vo2max_method, algorithm_version, inputs_hash, computed_at
            ) VALUES (?, ?, 'fallback', ?, 'seed', ?, ?, ?)
            """,
            [
                (
                    activity_id,
                    load,
                    48 + activity_id,
                    CURRENT_ALGORITHM_VERSION,
                    f"e2e-{activity_id}",
                    now,
                )
                for activity_id, _garmin_id, _day, _duration, _distance, load, _title in activities
            ],
        )
        conn.execute(
            """
            INSERT INTO activity_analysis (
                activity_id, trimp, trimp_method, effective_vo2max,
                vo2max_method, algorithm_version, inputs_hash, computed_at
            ) VALUES (?, ?, 'fallback', ?, 'seed', ?, ?, ?)
            """,
            (4, 66, 47, CURRENT_ALGORITHM_VERSION, "e2e-4", now),
        )
        stream_start = datetime.fromisoformat(_local_datetime(today, 7))
        stream_rows = []
        distance_m = 0.0
        for second in range(121):
            running = second < 65 or second >= 95
            pace = 300.0 if running else 600.0
            cadence = 172.0 if running else 108.0
            distance_m += 1000.0 / pace
            stream_rows.append(
                (
                    1,
                    (stream_start + timedelta(seconds=second)).isoformat(),
                    145 + min(second // 20, 5),
                    pace,
                    cadence,
                    distance_m,
                    25.04 + second * 0.00002,
                    121.56 + second * 0.00002,
                )
            )
        conn.executemany(
            """
            INSERT INTO activity_records (
                activity_id, timestamp, hr, pace_s_per_km, cadence_spm,
                distance_m, lat, lon
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            stream_rows,
        )
        conn.execute(
            """
            INSERT INTO activity_laps (
                activity_id, lap_index, duration_s, distance_m, avg_hr, avg_pace_s_per_km
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (1, 1, 600, 2000, 148, 300),
        )
        conn.execute(
            """
            INSERT INTO activity_zones (
                activity_id, zone_type, zone_index, time_s, low_bound, high_bound
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (1, "hr", 1, 600, 120, 140),
        )
        conn.executemany(
            """
            INSERT INTO activity_zones (
                activity_id, zone_type, zone_index, time_s, low_bound, high_bound
            ) VALUES (4, 'hr', ?, ?, ?, ?)
            """,
            [
                (1, 900, 100, 120),
                (2, 1500, 121, 145),
                (3, 1200, 146, 165),
            ],
        )
        conn.executemany(
            """
            INSERT INTO daily_analysis (
                date, ctl, atl, tsb, ctl_pct_all_time_max, atl_pct_all_time_max,
                ac_ratio, monotony, training_strain, effective_vo2max_shape,
                marathon_shape, recovery_score, recovery_band, algorithm_version, computed_at
            ) VALUES (?, ?, ?, ?, 80, 70, 1.1, 0.4, ?, 50, 60, ?, 'green', ?, ?)
            """,
            [
                (
                    (today - timedelta(days=offset)).isoformat(),
                    90 + offset,
                    70 + offset,
                    20 - offset,
                    100 + offset,
                    80 - min(offset, 20),
                    CURRENT_ALGORITHM_VERSION,
                    now,
                )
                for offset in range(30, -1, -1)
            ],
        )
        conn.execute(
            """
            INSERT INTO daily_wellness (
                date, resting_hr, avg_stress, sleep_score, sleep_duration_s
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (today.isoformat(), 50, 20, 85, 28800),
        )
        conn.execute(
            """
            INSERT INTO hrv_nightly (
                date, status, weekly_avg_ms, last_night_avg_ms, last_night_5min_high_ms
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (today.isoformat(), "balanced", 50, 52, 60),
        )
        conn.execute(
            """
            INSERT INTO training_status_daily (
                date, training_status, vo2max_running, vo2max_cycling,
                chronic_load, acute_load, load_ratio
            ) VALUES (?, 'PRODUCTIVE', 52, 48, 90, 70, 0.78)
            """,
            (today.isoformat(),),
        )
        conn.executemany(
            """
            INSERT INTO lt_estimates (
                date, activity_id, method, sport, lthr_bpm,
                lt_pace_s_per_km, lt_power_w, hrvt1_bpm, hrvt2_bpm,
                alpha1_mean, artifact_pct, quality
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    (today - timedelta(days=3)).isoformat(),
                    3,
                    "garmin",
                    "running",
                    170,
                    270,
                    300,
                    None,
                    None,
                    None,
                    None,
                    "ok",
                ),
                (
                    (today - timedelta(days=1)).isoformat(),
                    1,
                    "dfa_a1",
                    "running",
                    None,
                    None,
                    None,
                    151,
                    167,
                    0.72,
                    0.01,
                    "ok",
                ),
                (
                    (today - timedelta(days=2)).isoformat(),
                    4,
                    "hr_deflection",
                    "cycling",
                    160,
                    None,
                    255,
                    None,
                    None,
                    None,
                    None,
                    "ok",
                ),
            ],
        )
        conn.execute(
            """
            INSERT INTO personal_records (
                type, value, unit, achieved_at, activity_id
            ) VALUES ('fastest_5k', 1500, 's', ?, 2)
            """,
            (_local_datetime(today - timedelta(days=1), 7, 30),),
        )
        conn.execute(
            """
            INSERT INTO badges (
                garmin_badge_id, name, earned_at, category
            ) VALUES (9100, 'E2E Consistency', ?, 'running')
            """,
            (_local_datetime(today, 8),),
        )
        conn.execute(
            """
            INSERT INTO daily_notes (
                date, mental_state, fatigue, stress, soreness, note, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (today.isoformat(), 4, 2, 2, 1, "seeded recovery note", now),
        )
        conn.execute(
            """
            INSERT INTO health_events (
                event_type, start_date, end_date, severity, body_part,
                title, notes, created_at, updated_at
            ) VALUES ('injury', ?, NULL, 2, 'calf', 'Seeded event', 'browser context', ?, ?)
            """,
            (today.isoformat(), now, now),
        )
        conn.execute(
            """
            INSERT INTO training_plans (id, created_at, start_date, race_date, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                1,
                now,
                (today - timedelta(days=7)).isoformat(),
                (today + timedelta(days=60)).isoformat(),
                "active",
            ),
        )
        conn.execute(
            """
            INSERT INTO plan_workouts (
                id, plan_id, date, sport, workout_type, target_load,
                target_duration_s, status, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'planned', ?)
            """,
            (1, 1, today.isoformat(), "running", "long", 72, 3600, "browser match"),
        )
        conn.execute(
            """
            INSERT INTO sync_runs (
                started_at, ended_at, mode, status, items_synced, notes
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (now, now, "api", "success", len(activities), "seeded"),
        )
        conn.commit()


def _make_config() -> Path:
    root = Path(tempfile.mkdtemp(prefix="opentrainer-e2e-"))
    db_path = root / "data" / "tracker.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.toml"
    config_path.write_text(
        f"""
[paths]
data_dir = "{(root / 'data').as_posix()}"
db_path = "{db_path.as_posix()}"
raw_dir = "{(root / 'data' / 'raw').as_posix()}"
log_dir = "{(root / 'data' / 'logs').as_posix()}"

[garmin]
email = "e2e@example.com"

[sync]
backfill_since = "2026-01-01"
daily_overlap_days = 1

[fit]
mount_candidates = []
""",
        encoding="utf-8",
    )
    apply_migrations(db_path)
    _seed_database(db_path)
    return config_path


def _reset_database(config_path: Path) -> None:
    """Return the disposable E2E data directory to its canonical seed."""
    config = load_config(config_path)
    temporary_root = config_path.resolve().parent
    data_dir = config.data_dir.resolve()
    if not temporary_root.name.startswith("opentrainer-e2e-"):
        raise RuntimeError("Refusing to reset a non-E2E temporary root")
    try:
        data_dir.relative_to(temporary_root)
    except ValueError:
        raise RuntimeError("Refusing to reset data outside the E2E temporary root") from None
    if data_dir == temporary_root:
        raise RuntimeError("Refusing to reset the E2E temporary root itself")
    for managed_path in (config.db_path, config.raw_dir, config.log_dir):
        try:
            managed_path.resolve().relative_to(data_dir)
        except ValueError:
            raise RuntimeError(
                "Refusing to reset an E2E config with paths outside its data directory"
            ) from None

    if data_dir.exists():
        shutil.rmtree(data_dir)
    data_dir.mkdir(parents=True)
    apply_migrations(config.db_path)
    _seed_database(config.db_path)


def _create_e2e_app(config_path: Path, *, web_root: Path):
    """Create the test-only app and expose a deterministic per-test reset."""
    config = load_config(config_path)
    app = create_app(config, web_root=web_root)

    @app.post("/__e2e__/reset", include_in_schema=False)
    async def reset_e2e_database() -> dict[str, str]:
        _reset_database(config_path)
        return {"status": "reset"}

    return _SerializedE2EApp(app)


def run_disposable_server(host: str, port: int, *, web_root: Path) -> None:
    """Start the seeded server and remove its temporary root on every exit."""
    if not is_loopback_bind_address(host):
        raise ValueError(f"E2E server only accepts a loopback host, got {host!r}")
    web_root = web_root.resolve()
    if not (web_root / "index.html").is_file():
        raise FileNotFoundError(
            f"Vite build is missing: expected {web_root / 'index.html'}"
        )
    config_path = _make_config()
    try:
        uvicorn.run(
            _create_e2e_app(config_path, web_root=web_root),
            host=host,
            port=port,
            log_level="warning",
        )
    finally:
        shutil.rmtree(config_path.parent, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=4173)
    parser.add_argument(
        "--web-root",
        type=Path,
        required=True,
        help="Existing Vite build directory to serve (must contain index.html)",
    )
    args = parser.parse_args()
    run_disposable_server(args.host, args.port, web_root=args.web_root)


if __name__ == "__main__":
    main()
