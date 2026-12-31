import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.raw_store import save_api_json
from opentrainer.sync.reparse import reparse_api_dir


def test_reparse_rebuilds_daily_wellness(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    payload = {
        "calendarDate": "2026-05-01",
        "restingHeartRate": 50,
        "totalSteps": 10000,
    }
    with sqlite3.connect(db) as conn:
        save_api_json(conn, raw_dir, endpoint="daily_wellness",
                      day=date(2026, 5, 1), payload=payload)

    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM daily_wellness")

    reparse_api_dir(db_path=db, raw_dir=raw_dir)

    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT resting_hr, steps FROM daily_wellness WHERE date='2026-05-01'"
        ).fetchone()
        assert row == (50, 10000)


def test_reparse_rebuilds_intraday_hr(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    payload = {
        "calendarDate": "2026-05-01",
        "heartRateValues": [
            ["2026-05-01T12:00:00Z", 70],
            ["2026-05-01T12:01:00Z", None],
            ["2026-05-01T12:02:00Z", 72],
        ],
    }
    with sqlite3.connect(db) as conn:
        save_api_json(conn, raw_dir, endpoint="intraday_hr",
                      day=date(2026, 5, 1), payload=payload)
        # Simulate a schema-migration scenario by wiping the parsed table.
        conn.execute("DELETE FROM intraday_hr")

    reparse_api_dir(db_path=db, raw_dir=raw_dir)

    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT timestamp, hr FROM intraday_hr ORDER BY timestamp"
        ).fetchall()
        # Null sample is filtered out.
        assert rows == [
            ("2026-05-01T12:00:00Z", 70),
            ("2026-05-01T12:02:00Z", 72),
        ]


def test_reparse_skips_empty_training_status_envelope(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    payload = {
        "mostRecentTrainingStatus": None,
        "mostRecentVO2Max": None,
        "mostRecentTrainingLoadBalance": None,
        "heatAltitudeAcclimationDTO": None,
    }
    with sqlite3.connect(db) as conn:
        save_api_json(
            conn,
            raw_dir,
            endpoint="training_status",
            day=date(2026, 5, 1),
            payload=payload,
        )

    assert reparse_api_dir(db_path=db, raw_dir=raw_dir) == 1
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM training_status_daily"
        ).fetchone() == (0,)


def test_reparse_rebuilds_intraday_stress_and_spo2(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    stress = {
        "stressValuesArray": [
            ["2026-05-01T12:00:00Z", 25],
            ["2026-05-01T12:01:00Z", -1],
        ],
    }
    spo2 = {
        "spo2HourlyAverages": [
            ["2026-05-01T03:00:00Z", 96],
        ],
    }
    with sqlite3.connect(db) as conn:
        save_api_json(conn, raw_dir, endpoint="intraday_stress",
                      day=date(2026, 5, 1), payload=stress)
        save_api_json(conn, raw_dir, endpoint="intraday_spo2",
                      day=date(2026, 5, 1), payload=spo2)

    reparse_api_dir(db_path=db, raw_dir=raw_dir)

    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT stress_score FROM intraday_stress "
            "WHERE timestamp='2026-05-01T12:00:00Z'"
        ).fetchone() == (25,)
        assert conn.execute(
            "SELECT spo2_pct FROM intraday_spo2 "
            "WHERE timestamp='2026-05-01T03:00:00Z'"
        ).fetchone() == (96,)


def test_reparse_backfills_sleep_duration_from_payloads_already_on_disk(tmp_path):
    # The projection stopped writing these columns for a while. The raw sleep
    # responses kept carrying the values, so history is recoverable without
    # asking Garmin for anything again — but only if reparse knows the domain,
    # which it did not.
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    day = raw_dir / "api" / "2026" / "05"
    day.mkdir(parents=True)
    (day / "sleep-2026-05-01.json").write_text(
        json.dumps(
            {
                "dailySleepDTO": {
                    "calendarDate": "2026-05-01",
                    "sleepTimeSeconds": 23_220,
                    "deepSleepSeconds": 4_800,
                    "sleepScores": {"overall": {"value": 80}},
                }
            }
        ),
        encoding="utf-8",
    )
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "INSERT INTO daily_wellness (date, sleep_score) VALUES ('2026-05-01', 80)"
        )

    assert reparse_api_dir(db_path=db, raw_dir=raw_dir) == 1

    with closing(sqlite3.connect(db)) as conn:
        row = conn.execute(
            "SELECT sleep_duration_s, sleep_deep_s FROM daily_wellness "
            "WHERE date = '2026-05-01'"
        ).fetchone()
    assert row == (23_220.0, 4_800.0)


def test_reparse_does_not_hand_zone_payloads_to_the_activity_parser(tmp_path):
    # activity-zones-*.json is a JSON array from a different domain that only
    # shares the prefix. A startswith("activity-") match handed it to the
    # activity parser, which raised on the first one and aborted the whole run
    # — so no later file was reparsed either.
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    day = raw_dir / "api" / "2026" / "05"
    day.mkdir(parents=True)
    (day / "activity-zones-123-2026-05-01.json").write_text(
        json.dumps([{"zoneNumber": 1, "secsInZone": 600}]), encoding="utf-8"
    )
    (day / "daily_wellness-2026-05-02.json").write_text(
        json.dumps({"calendarDate": "2026-05-02", "restingHeartRate": 47}),
        encoding="utf-8",
    )

    # The wellness file sorts after the zones file, so it only lands if the
    # zones file no longer stops the walk.
    assert reparse_api_dir(db_path=db, raw_dir=raw_dir) >= 1

    with closing(sqlite3.connect(db)) as conn:
        row = conn.execute(
            "SELECT resting_hr FROM daily_wellness WHERE date = '2026-05-02'"
        ).fetchone()
    assert row == (47,)
