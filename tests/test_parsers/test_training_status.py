import json
from pathlib import Path

from opentrainer.parsers.training_status import (
    is_empty_training_status_row,
    parse_training_status,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "api"


def test_parse_training_status_nested_payload_shape():
    """The synthetic Garmin-shaped payload uses the nested device structure."""
    data = json.loads((FIXTURES / "training_status_sample.json").read_text(encoding="utf-8"))
    row = parse_training_status(data)
    assert row["date"] == "2030-01-15"
    assert row["training_status"] == "MAINTAINING"
    assert row["acute_load"] == 400
    assert row["chronic_load"] == 380
    assert abs(row["load_ratio"] - 1.05) < 1e-6
    assert row["vo2max_running"] == 50.0
    assert row["vo2max_cycling"] == 48.0
    # These come from endpoints we don't sync — should all be None.
    assert row["lactate_threshold_hr"] is None
    assert row["ftp_w"] is None
    assert row["endurance_score"] is None
    assert row["hill_score"] is None
    assert row["race_predictor_5k_s"] is None
    assert row["race_predictor_10k_s"] is None
    assert row["race_predictor_hm_s"] is None
    assert row["race_predictor_m_s"] is None


def test_parse_training_status_handles_empty_payload():
    """No `mostRecentTrainingStatus` block at all — should return Nones, not crash."""
    row = parse_training_status({})
    assert row["date"] is None
    assert row["training_status"] is None
    assert row["acute_load"] is None
    assert row["vo2max_running"] is None
    assert is_empty_training_status_row(row) is True


def test_parse_training_status_empty_envelope_is_no_observation():
    row = parse_training_status(
        {
            "mostRecentTrainingStatus": None,
            "mostRecentVO2Max": None,
            "mostRecentTrainingLoadBalance": None,
            "heatAltitudeAcclimationDTO": None,
        }
    )

    assert row["date"] is None
    assert is_empty_training_status_row(row) is True


def test_parse_training_status_value_without_date_is_not_empty():
    row = parse_training_status({"vO2MaxRunning": 0.0})

    assert row["date"] is None
    assert row["vo2max_running"] == 0.0
    assert is_empty_training_status_row(row) is False


def test_parse_training_status_flat_fallback():
    """Older flat fixtures keep working as a fallback shape."""
    flat = {
        "calendarDate": "2026-05-01",
        "trainingStatus": "MAINTAINING",
        "acuteLoad": 420.0,
        "chronicLoad": 410.0,
        "loadRatio": 1.02,
        "vO2MaxRunning": 50.0,
    }
    row = parse_training_status(flat)
    assert row["date"] == "2026-05-01"
    assert row["training_status"] == "MAINTAINING"
    assert row["acute_load"] == 420.0
    assert row["chronic_load"] == 410.0
    assert row["load_ratio"] == 1.02
    assert row["vo2max_running"] == 50.0
