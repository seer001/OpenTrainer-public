"""The demo dataset is a published fixture, so its values must stay plausible.

These assertions are deliberately about physiology and units rather than exact
numbers: they are what catches a metres/kilometres slip or a pace that would
imply a world record, which an equality check against a golden blob would not.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date

import pytest

from opentrainer.db.migrate import apply_migrations
from opentrainer.demo import (
    DEMO_MARKER_KEY,
    DemoDataError,
    existing_activity_count,
    generate,
    is_demo_database,
)
from tests.support import plain_output

AS_OF = date(2026, 8, 25)

_CONFIG = """
[paths]
data_dir = "data"
db_path = "data/tracker.db"
raw_dir = "data/raw"
log_dir = "data/logs"

[garmin]
email = "user@example.com"

[sync]
backfill_since = "2020-01-01"
daily_overlap_days = 3

[fit]
mount_candidates = []
"""


@pytest.fixture
def demo_db(tmp_path):
    db_path = tmp_path / "demo.db"
    apply_migrations(db_path)
    generate(db_path, as_of=AS_OF, days=180)
    return db_path


def _rows(db_path, sql, *params):
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(sql, params)]


def test_generation_is_deterministic_for_a_seed(tmp_path):
    first, second = tmp_path / "a.db", tmp_path / "b.db"
    for path in (first, second):
        apply_migrations(path)
        generate(path, as_of=AS_OF, days=90, seed=7)

    columns = "start_time, sport, duration_s, distance_m, avg_hr"
    assert _rows(first, f"SELECT {columns} FROM activities ORDER BY id") == _rows(
        second, f"SELECT {columns} FROM activities ORDER BY id"
    )


def test_a_different_seed_produces_a_different_dataset(tmp_path):
    first, second = tmp_path / "a.db", tmp_path / "b.db"
    for path, seed in ((first, 1), (second, 2)):
        apply_migrations(path)
        generate(path, as_of=AS_OF, days=90, seed=seed)

    assert _rows(first, "SELECT duration_s FROM activities ORDER BY id") != _rows(
        second, "SELECT duration_s FROM activities ORDER BY id"
    )


def test_running_pace_is_physiologically_plausible(demo_db):
    runs = _rows(
        demo_db,
        "SELECT duration_s, distance_m FROM activities WHERE sport = 'running'",
    )
    assert runs, "the demo athlete must run"
    for run in runs:
        pace_s_per_km = run["duration_s"] / (run["distance_m"] / 1000)
        # Anything outside this band means a unit slip, not a training session.
        assert 180 <= pace_s_per_km <= 600, pace_s_per_km


def test_cycling_speed_is_physiologically_plausible(demo_db):
    rides = _rows(
        demo_db,
        "SELECT duration_s, distance_m FROM activities WHERE sport = 'cycling'",
    )
    assert rides, "the demo athlete must ride"
    for ride in rides:
        kmh = ride["distance_m"] / 1000 / (ride["duration_s"] / 3600)
        assert 12 <= kmh <= 50, kmh


def test_every_day_in_the_window_has_wellness_and_hrv(demo_db):
    wellness = _rows(demo_db, "SELECT date FROM daily_wellness ORDER BY date")
    hrv = _rows(demo_db, "SELECT date FROM hrv_nightly ORDER BY date")
    assert len(wellness) == 180
    assert [row["date"] for row in wellness] == [row["date"] for row in hrv]
    assert wellness[-1]["date"] == AS_OF.isoformat()


def test_sleep_stages_sum_to_the_recorded_duration(demo_db):
    for row in _rows(
        demo_db,
        """
        SELECT sleep_duration_s, sleep_deep_s, sleep_light_s, sleep_rem_s, sleep_awake_s
        FROM daily_wellness
        """,
    ):
        stages = (
            row["sleep_deep_s"] + row["sleep_light_s"] + row["sleep_rem_s"] + row["sleep_awake_s"]
        )
        assert stages == pytest.approx(row["sleep_duration_s"], abs=1.0)


def test_zone_times_sum_to_the_session_duration(demo_db):
    for row in _rows(
        demo_db,
        """
        SELECT a.duration_s AS duration_s, sum(z.time_s) AS zone_total
        FROM activities a JOIN activity_zones z ON z.activity_id = a.id
        GROUP BY a.id
        """,
    ):
        assert row["zone_total"] == pytest.approx(row["duration_s"], abs=1.0)


def test_lap_distances_sum_to_the_activity_distance(demo_db):
    for row in _rows(
        demo_db,
        """
        SELECT a.distance_m AS distance_m, sum(l.distance_m) AS lap_total
        FROM activities a JOIN activity_laps l ON l.activity_id = a.id
        GROUP BY a.id
        """,
    ):
        assert row["lap_total"] == pytest.approx(row["distance_m"], rel=0.001)


def test_personal_records_point_at_generated_activities(demo_db):
    records = _rows(
        demo_db,
        """
        SELECT p.type, p.value, p.unit, a.sport
        FROM personal_records p JOIN activities a ON a.id = p.activity_id
        """,
    )
    assert {record["type"] for record in records} == {"5k", "10k", "longest_run"}
    assert all(record["sport"] == "running" for record in records)
    five_k = next(record for record in records if record["type"] == "5k")
    assert 900 <= five_k["value"] <= 3000  # 15:00 to 50:00


def test_resting_heart_rate_trends_down_as_fitness_builds(tmp_path):
    db_path = tmp_path / "demo.db"
    apply_migrations(db_path)
    generate(db_path, as_of=AS_OF, days=540)
    values = [
        row["resting_hr"]
        for row in _rows(db_path, "SELECT resting_hr FROM daily_wellness ORDER BY date")
    ]
    first_month = sum(values[:30]) / 30
    last_month = sum(values[-30:]) / 30
    assert last_month < first_month


def test_the_database_is_marked_synthetic(demo_db):
    assert is_demo_database(demo_db)
    with sqlite3.connect(demo_db) as conn:
        payload = json.loads(
            conn.execute(
                "SELECT value_json FROM app_preferences WHERE key = ?", (DEMO_MARKER_KEY,)
            ).fetchone()[0]
        )
    assert payload["synthetic"] is True
    assert payload["to"] == AS_OF.isoformat()


def test_a_fresh_database_is_not_marked_as_demo(tmp_path):
    db_path = tmp_path / "empty.db"
    apply_migrations(db_path)
    assert is_demo_database(db_path) is False
    assert existing_activity_count(db_path) == 0


def test_regenerating_replaces_rather_than_accumulates(demo_db):
    before = existing_activity_count(demo_db)
    generate(demo_db, as_of=AS_OF, days=180)
    assert existing_activity_count(demo_db) == before


def test_too_short_a_window_is_refused(tmp_path):
    db_path = tmp_path / "demo.db"
    apply_migrations(db_path)
    with pytest.raises(DemoDataError, match="at least 14 days"):
        generate(db_path, as_of=AS_OF, days=13)


def test_cli_refuses_to_overwrite_a_database_holding_real_activities(tmp_path):
    """The generator deletes projections, so it must not run over real data."""
    from typer.testing import CliRunner

    from opentrainer.cli import app

    config_path = tmp_path / "config.toml"
    db_path = tmp_path / "data" / "tracker.db"
    db_path.parent.mkdir(parents=True)
    config_path.write_text(_CONFIG, encoding="utf-8")
    apply_migrations(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO activities (source, source_activity_id, start_time, sport)"
            "VALUES ('garmin', 1, ?, 'running')",
            ("2026-08-25T07:00:00+08:00",),
        )
        conn.commit()

    result = CliRunner().invoke(app, ["--config", str(config_path), "demo", "--apply"])

    assert result.exit_code == 1
    # Rich wraps the message, so match on the words rather than the whole line.
    collapsed = " ".join(plain_output(result.output).split())
    assert "already holds 1 real activities" in collapsed
    assert "--force" in collapsed
    assert existing_activity_count(db_path) == 1


def test_cli_dry_run_reports_intent_without_writing(tmp_path):
    from typer.testing import CliRunner

    from opentrainer.cli import app

    config_path = tmp_path / "config.toml"
    config_path.write_text(_CONFIG, encoding="utf-8")

    result = CliRunner().invoke(app, ["--config", str(config_path), "demo"])

    assert result.exit_code == 0
    assert "dry run" in plain_output(result.output)
    assert existing_activity_count(tmp_path / "data" / "tracker.db") == 0


def test_demo_creates_and_activates_one_training_plan(tmp_path):
    """Planning is a headline workflow, so a demo instance must not land on it empty."""
    from opentrainer.analysis.planning import store
    from opentrainer.analysis.rebuild import ensure_analysis_current
    from opentrainer.config import load_config
    from opentrainer.demo import create_training_plan

    config_path = tmp_path / "config.toml"
    config_path.write_text(_CONFIG, encoding="utf-8")
    config = load_config(config_path)
    config.db_path.parent.mkdir(parents=True, exist_ok=True)
    apply_migrations(config.db_path)
    generate(config.db_path, as_of=AS_OF, days=180)
    ensure_analysis_current(config, as_of=AS_OF)

    plan_id = create_training_plan(config, as_of=AS_OF)

    assert plan_id is not None
    assert store.active_plan(config) == plan_id
    loaded = store.load_plan(config, plan_id)
    assert loaded["plan"]["race_date"] > AS_OF.isoformat()
    assert loaded["plan"]["event_type"] == "hm"
    assert loaded["phases"], "an activated plan must have phases"
    assert loaded["workouts"], "an activated plan must have workouts"
    # The 14-day menu on the Planning page reads from here.
    upcoming = [w for w in loaded["workouts"] if w["date"] >= AS_OF.isoformat()]
    assert len(upcoming) >= 14


def test_generated_timestamps_are_stored_in_utc(demo_db):
    """Same storage rule as every other activity writer; see migration notes."""
    for row in _rows(demo_db, "SELECT start_time, end_time FROM activities"):
        assert row["start_time"].endswith("+00:00"), row["start_time"]
        assert row["end_time"].endswith("+00:00"), row["end_time"]


def test_every_generated_activity_is_reachable_by_its_own_date_range(tmp_path):
    """A local-offset timestamp would silently drop rows out of date filters."""
    from fastapi.testclient import TestClient

    from opentrainer.api.app import create_app
    from opentrainer.config import load_config

    config_path = tmp_path / "config.toml"
    config_path.write_text(_CONFIG, encoding="utf-8")
    config = load_config(config_path)
    config.db_path.parent.mkdir(parents=True, exist_ok=True)
    apply_migrations(config.db_path)
    generate(config.db_path, as_of=AS_OF, days=60)

    client = TestClient(create_app(config), base_url="http://localhost")
    listed = client.get(
        "/api/v1/activities",
        params={"from": "2026-06-27", "to": AS_OF.isoformat(), "page_size": 200},
    ).json()

    assert listed["total"] == existing_activity_count(config.db_path)
