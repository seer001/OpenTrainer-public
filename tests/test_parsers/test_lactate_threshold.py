import json
from pathlib import Path

import pytest

from opentrainer.parsers.lactate_threshold import (
    parse_lactate_threshold_latest,
    parse_lactate_threshold_latest_rows,
    parse_lactate_threshold_range,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "api"


def test_parse_latest_maps_hr_speed_ftp():
    data = json.loads(
        (FIXTURES / "lactate_threshold_latest_sample.json").read_text(encoding="utf-8")
    )
    rows = parse_lactate_threshold_latest_rows(data)
    assert [(row["sport"], row["lthr_bpm"], row["lt_power_w"]) for row in rows] == [
        ("running", 170, 300),
        ("cycling", 160, None),
    ]
    row = rows[0]
    assert row["date"] == "2030-01-15"
    assert row["method"] == "garmin"
    assert row["activity_id"] is None
    assert row["sport"] == "running"
    assert row["lthr_bpm"] == 170
    # Synthetic raw 0.4 * 10 = 4.0 m/s.
    assert row["lt_speed_mps"] == pytest.approx(4.0)
    assert row["lt_power_w"] == 300
    assert row["lt_pace_s_per_km"] == pytest.approx(250.0)
    assert row["quality"] == "ok"
    # raw_json round-trips
    assert json.loads(row["raw_json"])["power"]["functionalThresholdPower"] == 300


def test_parse_latest_derives_pace_from_scaled_speed():
    # raw 0.4 * 10 = 4.0 m/s -> 1000 / 4.0 = 250 s/km
    data = {"speed_and_heart_rate": {"calendarDate": "2026-06-02", "speed": 0.4, "heartRate": 170}}
    row = parse_lactate_threshold_latest(data)
    assert row["lt_speed_mps"] == pytest.approx(4.0)
    assert row["lt_pace_s_per_km"] == pytest.approx(250.0)
    assert row["lt_power_w"] is None


def test_parse_latest_pace_guarded_when_out_of_band():
    # raw 0.05 * 10 = 0.5 m/s (below the plausible band) -> pace None, speed still stored
    data = {"speed_and_heart_rate": {"calendarDate": "2026-06-02", "speed": 0.05, "heartRate": 170}}
    row = parse_lactate_threshold_latest(data)
    assert row["lt_speed_mps"] == pytest.approx(0.5)
    assert row["lt_pace_s_per_km"] is None


def test_parse_latest_empty_returns_none():
    assert parse_lactate_threshold_latest({}) is None
    assert parse_lactate_threshold_latest(None) is None


def test_parse_range_yields_one_row_per_point():
    data = json.loads(
        (FIXTURES / "lactate_threshold_range_sample.json").read_text(encoding="utf-8")
    )
    rows = parse_lactate_threshold_range(data)
    assert len(rows) == 2
    assert rows[0]["date"] == "2030-01-01"
    assert rows[0]["method"] == "garmin"
    assert rows[0]["activity_id"] is None
    # Synthetic raw 0.4 * 10 = 4.0 m/s, with in-band pace.
    assert rows[0]["lt_speed_mps"] == pytest.approx(4.0)
    assert rows[0]["lt_pace_s_per_km"] == pytest.approx(250.0)
    assert rows[0]["lthr_bpm"] is None
    assert rows[0]["lt_power_w"] is None


def test_parse_range_empty_returns_list():
    assert parse_lactate_threshold_range({}) == []
    assert parse_lactate_threshold_range(None) == []


def test_parse_latest_date_falls_back_to_power():
    data = {
        "power": {
            "calendarDate": "2026-03-15T08:00:00.0",
            "sport": "RUNNING",
            "functionalThresholdPower": 360,
        }
    }
    row = parse_lactate_threshold_latest(data)
    assert row["date"] == "2026-03-15"
    assert row["lt_power_w"] == 360
    assert row["lthr_bpm"] is None


def test_cycling_power_is_never_attached_to_running():
    payload = {
        "speed_and_heart_rate": {
            "calendarDate": "2026-03-15",
            "heartRate": 174,
            "heartRateCycling": 162,
        },
        "power": {
            "calendarDate": "2026-03-15",
            "sport": "CYCLING",
            "functionalThresholdPower": 285,
            "isStale": False,
        },
    }
    rows = parse_lactate_threshold_latest_rows(payload)
    assert [(row["sport"], row["lt_power_w"]) for row in rows] == [
        ("running", None),
        ("cycling", 285),
    ]


@pytest.mark.parametrize("sport", [None, "UNKNOWN", 42])
def test_unknown_power_sport_is_not_guessed(sport):
    payload = {
        "power": {
            "calendarDate": "2026-03-15",
            "sport": sport,
            "functionalThresholdPower": 360,
        }
    }
    assert parse_lactate_threshold_latest_rows(payload) == []


def test_stale_power_is_not_a_current_threshold():
    payload = {
        "power": {
            "calendarDate": "2026-03-15",
            "sport": "RUNNING",
            "functionalThresholdPower": 360,
            "isStale": True,
        }
    }
    assert parse_lactate_threshold_latest_rows(payload) == []


def test_power_without_its_own_date_is_not_assigned_to_hr_date():
    payload = {
        "speed_and_heart_rate": {
            "calendarDate": "2026-03-14",
            "heartRate": 174,
        },
        "power": {
            "sport": "RUNNING",
            "functionalThresholdPower": 360,
        },
    }
    rows = parse_lactate_threshold_latest_rows(payload)
    assert len(rows) == 1
    assert rows[0]["date"] == "2026-03-14"
    assert rows[0]["lt_power_w"] is None


def test_power_keeps_its_own_date_and_sport():
    payload = {
        "speed_and_heart_rate": {
            "calendarDate": "2026-03-14",
            "heartRate": 174,
        },
        "power": {
            "calendarDate": "2026-03-15",
            "sport": "RUNNING",
            "functionalThresholdPower": 360,
        },
    }
    rows = parse_lactate_threshold_latest_rows(payload)
    assert [(row["date"], row["lthr_bpm"], row["lt_power_w"]) for row in rows] == [
        ("2026-03-14", 174, None),
        ("2026-03-15", None, 360),
    ]
