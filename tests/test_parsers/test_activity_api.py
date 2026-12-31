import json
from pathlib import Path

from opentrainer.parsers.activity import parse_api_activity

FIXTURES = Path(__file__).parent.parent / "fixtures" / "api"


def _row():
    data = json.loads((FIXTURES / "activity_running_sample.json").read_text(encoding="utf-8"))
    return data, parse_api_activity(data)


def test_parse_api_running_activity_core_fields():
    _, row = _row()
    assert row["source"] == "garmin"
    assert row["source_activity_id"] == "424242"
    assert row["sport"] == "running"
    assert row["sub_sport"] == "uncategorized"
    # startTimeGMT comes from the synthetic summaryDTO payload.
    assert row["start_time"] == "2030-01-15T06:00:00+00:00"
    # movingDuration preferred over duration / elapsedDuration
    assert row["duration_s"] == 1800.0
    assert row["distance_m"] == 5000.0
    assert row["avg_hr"] == 150.0
    assert row["max_hr"] == 170.0
    assert row["min_hr"] == 100.0
    assert row["calories"] == 400.0
    assert row["elevation_gain_m"] == 50.0
    assert row["total_descent_m"] == 48.0


def test_parse_api_running_dynamics():
    _, row = _row()
    assert row["avg_cadence_spm"] == 180.0
    assert row["max_cadence_spm"] == 190.0
    # strideLength in the payload is cm (100); schema expects m (1.0).
    assert row["avg_stride_length_m"] == 1.0
    assert row["avg_vertical_oscillation_cm"] == 8.0
    assert row["avg_vertical_ratio_pct"] == 8.0
    assert row["avg_ground_contact_time_ms"] == 250.0
    # gctBalance not present in `/activity/<id>` for runs
    assert row["avg_gct_balance_pct"] is None
    assert row["avg_running_power_w"] == 250.0
    assert row["np_running_power_w"] == 260.0
    # cycling-power fields stay None for running activities
    assert row["avg_power_w"] is None
    assert row["np_power_w"] is None


def test_parse_api_training_load_fields():
    _, row = _row()
    assert row["training_effect_aerobic"] == 3.0
    assert row["training_effect_anaerobic"] == 1.0
    assert row["aerobic_te_label"] == "IMPROVING_AEROBIC_BASE_8"
    assert row["anaerobic_te_label"] == "MINOR_ANAEROBIC_BENEFIT_1"
    assert row["training_load_focus"] == "AEROBIC_BASE"
    assert row["exercise_load"] == 80.0
    # Fields the `/activity/<id>` endpoint does NOT return:
    assert row["epoc_ml_kg"] is None
    assert row["recovery_time_h"] is None
    assert row["performance_condition"] is None
    assert row["vo2max_after"] is None
    assert row["intensity_factor"] is None
    assert row["tss"] is None


def test_parse_api_body_battery_and_gap():
    _, row = _row()
    # body_battery_delta comes from summaryDTO.differenceBodyBattery
    assert row["body_battery_delta"] == -8
    # avgGradeAdjustedSpeed is m/s; pace s/km = 1000 / speed.
    assert row["grade_adjusted_pace_s_per_km"] == 300.0


def test_parse_api_weather_temp_is_scalar():
    _, row = _row()
    # averageTemperature is a top-level scalar in summaryDTO, not a dict
    assert isinstance(row["weather_temp_c"], float)
    assert row["weather_temp_c"] > 0


def test_parse_api_preserves_raw_json():
    data, row = _row()
    assert json.loads(row["raw_json"]) == data


def test_parse_api_minimal_top_level_payload_still_works():
    """Older minimal/test payloads keep the top-level shape — we fall back."""
    minimal = {
        "activityId": 1,
        "startTimeGMT": "2026-01-01T00:00:00",
        "activityType": {"typeKey": "cycling"},
        "distance": 1000.0,
        "averageHR": 130,
    }
    row = parse_api_activity(minimal)
    assert row["source"] == "garmin"
    assert row["source_activity_id"] == "1"
    assert row["sport"] == "cycling"
    assert row["start_time"] == "2026-01-01T00:00:00+00:00"
    assert row["distance_m"] == 1000.0
    assert row["avg_hr"] == 130


def test_parse_api_zero_moving_duration_falls_back_to_duration():
    """Indoor activities report movingDuration=0.0 — real time is in duration."""
    payload = {
        "activityId": 2,
        "summaryDTO": {
            "startTimeGMT": "2026-01-01T00:00:00",
            "movingDuration": 0.0,
            "duration": 2700.125,
            "elapsedDuration": 2701.5,
        },
        "activityTypeDTO": {"typeKey": "indoor_cycling"},
    }
    row = parse_api_activity(payload)
    assert row["duration_s"] == 2700.125


def test_parse_api_all_zero_durations_stay_zero():
    payload = {
        "activityId": 3,
        "summaryDTO": {
            "startTimeGMT": "2026-01-01T00:00:00",
            "movingDuration": 0.0,
            "duration": 0.0,
            "elapsedDuration": 0.0,
        },
        "activityTypeDTO": {"typeKey": "indoor_cycling"},
    }
    row = parse_api_activity(payload)
    assert row["duration_s"] == 0.0


def test_parse_api_missing_optional_returns_none():
    minimal = {
        "activityId": 1,
        "summaryDTO": {"startTimeGMT": "2026-01-01T00:00:00"},
        "activityTypeDTO": {"typeKey": "cycling"},
    }
    row = parse_api_activity(minimal)
    assert row["source"] == "garmin"
    assert row["source_activity_id"] == "1"
    assert row["sport"] == "cycling"
    assert row["avg_hr"] is None
    assert row["distance_m"] is None
    assert row["body_battery_delta"] is None
    assert row["grade_adjusted_pace_s_per_km"] is None


def test_parse_api_reads_the_summary_fields_that_were_being_discarded():
    """Every field here was already in the capture and dropped on the way in.

    The synthetic payload keeps representative values for every projected
    field without carrying a real athlete's measurements.
    """
    _, row = _row()

    assert row["moving_duration_s"] == 1800.0
    assert row["moderate_intensity_min"] == 5
    assert row["vigorous_intensity_min"] == 25
    assert row["stamina_potential_begin_pct"] == 100.0
    assert row["stamina_potential_end_pct"] == 75.0
    assert row["stamina_min_available_pct"] == 70.0
    assert row["total_steps"] == 5400
    assert row["max_power_w"] == 400.0
    assert row["min_power_w"] == 100.0
    assert row["total_work_kj"] == 123.4
    assert row["sweat_loss_ml"] == 500.0
    assert row["weather_temp_max_c"] == 22.0
    assert row["weather_temp_min_c"] == 18.0


def test_end_time_is_start_plus_elapsed_not_moving():
    """The column existed with no source at all, so it was empty everywhere.

    Elapsed is the right span: an activity that was paused still ended when it
    ended. Using movingDuration would report it finishing 2 seconds early here,
    and much earlier on a ride with a long coffee stop.
    """
    _, row = _row()
    # 2030-01-15T06:00:00 + 1810s
    assert row["end_time"] == "2030-01-15T06:30:10+00:00"


def test_garmin_subjective_scales_land_on_this_schema_s_ranges():
    """Connect stores RPE as {10, 20, … 100} and feel as {0, 25, 50, 75, 100}.

    The synthetic payload exercises one valid point on each documented grid.
    """
    _, row = _row()
    assert row["garmin_rpe"] == 6  # directWorkoutRpe 60
    assert row["garmin_feel"] == 3  # directWorkoutFeel 50


def test_garmin_subjective_values_stay_out_of_the_athlete_s_own_columns():
    """`rpe`/`feeling` are what the athlete typed here; these are not that.

    The archive replay path writes activities with replace_source=True, so
    parsing Garmin's answer into the same column would overwrite the athlete's
    the next time the archive replayed.
    """
    _, row = _row()
    assert "rpe" not in row
    assert "feeling" not in row


def test_a_subjective_value_off_the_expected_grid_is_dropped():
    from opentrainer.parsers.activity import _garmin_scale

    # On the grid.
    assert _garmin_scale(10, 10, 0, 10) == 1
    assert _garmin_scale(100, 10, 0, 10) == 10
    assert _garmin_scale(0, 25, 1, 5) == 1
    assert _garmin_scale(100, 25, 1, 5) == 5

    # Off it. An unrecognised value more likely means the API changed than that
    # Garmin added a gradation, and a wrong RPE is worse than a missing one.
    assert _garmin_scale(5, 10, 0, 10) is None
    assert _garmin_scale(10, 25, 1, 5) is None
    assert _garmin_scale(110, 10, 0, 10) is None
    assert _garmin_scale(0, 10, 0, 10) is None

    # Not a number at all — bools are ints in Python and must not slip through.
    assert _garmin_scale(True, 10, 0, 10) is None
    assert _garmin_scale("40", 10, 0, 10) is None
    assert _garmin_scale(None, 10, 0, 10) is None
