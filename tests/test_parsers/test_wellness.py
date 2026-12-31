import json
from pathlib import Path

from opentrainer.parsers.wellness import parse_api_sleep, parse_daily_wellness

FIXTURES = Path(__file__).parent.parent / "fixtures" / "api"


def test_parse_daily_wellness():
    data = json.loads((FIXTURES / "daily_wellness_sample.json").read_text(encoding="utf-8"))
    row = parse_daily_wellness(data)
    assert row["date"] == "2030-01-15"
    assert row["resting_hr"] == 50
    assert row["steps"] == 10000
    assert row["sleep_score"] == 80
    assert "sleep_duration_s" not in row
    assert "sleep_deep_s" not in row
    assert "sleep_light_s" not in row
    assert "sleep_rem_s" not in row
    assert "sleep_awake_s" not in row
    assert row["sleep_avg_spo2"] == 97
    assert row["avg_stress"] == 20
    assert row["body_battery_high"] == 90
    assert row["body_battery_low"] == 20
    assert row["calories_active"] == 600
    assert row["calories_bmr"] == 1500
    assert row["skin_temp_deviation_c"] == -0.1
    assert json.loads(row["raw_json"]) == data


def test_parse_api_sleep_supports_wrapped_payload_including_duration():
    row = parse_api_sleep(
        {
            "dailySleepDTO": {
                "calendarDate": "2026-05-01",
                "sleepTimeSeconds": 25_200,
                "deepSleepSeconds": 5_400,
                "lightSleepSeconds": 15_000,
                "remSleepSeconds": 4_800,
                "awakeSleepSeconds": 900,
                "averageSpO2Value": 95.5,
                "skinTempDeviationCelsius": -0.1,
                "sleepScores": {"overall": {"value": 87}},
            }
        }
    )

    # Sleep FIT describes stages better, but a watch that cannot be mounted for
    # FIT export never supplies one, and this payload carries the totals every
    # night. project_sleep_payload is where FIT keeps precedence.
    assert row == {
        "date": "2026-05-01",
        "sleep_score": 87,
        "sleep_avg_spo2": 95.5,
        "sleep_duration_s": 25_200,
        "sleep_deep_s": 5_400,
        "sleep_light_s": 15_000,
        "sleep_rem_s": 4_800,
        "sleep_awake_s": 900,
        "skin_temp_deviation_c": -0.1,
    }


def test_parse_api_sleep_reads_the_flat_payload_shape_too():
    row = parse_api_sleep(
        {"calendarDate": "2026-05-01", "sleepingSeconds": 21_600, "sleepScore": 70}
    )

    assert row["sleep_duration_s"] == 21_600
    assert row["sleep_score"] == 70


def test_parse_api_sleep_does_not_default_missing_values_to_zero():
    assert parse_api_sleep({"dailySleepDTO": {"calendarDate": "2026-05-01"}}) == {
        "date": "2026-05-01",
        "sleep_score": None,
        "sleep_avg_spo2": None,
        "sleep_duration_s": None,
        "sleep_deep_s": None,
        "sleep_light_s": None,
        "sleep_rem_s": None,
        "sleep_awake_s": None,
        "skin_temp_deviation_c": None,
    }


def test_parse_api_sleep_rejects_a_boolean_as_a_duration():
    # bool is an int in Python; True seconds of sleep is not a measurement.
    assert parse_api_sleep(
        {"calendarDate": "2026-05-01", "sleepTimeSeconds": True}
    )["sleep_duration_s"] is None
