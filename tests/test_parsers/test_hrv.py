import json
from pathlib import Path

from opentrainer.parsers.hrv import parse_hrv_nightly

FIXTURES = Path(__file__).parent.parent / "fixtures" / "api"


def test_parse_hrv_nested_payload_shape():
    """The synthetic Garmin-shaped payload wraps its summary in `hrvSummary`."""
    data = json.loads((FIXTURES / "hrv_sample.json").read_text(encoding="utf-8"))
    row = parse_hrv_nightly(data)
    assert row == {
        "date": "2030-01-15",
        "status": "BALANCED",
        "weekly_avg_ms": 60,
        "last_night_avg_ms": 62,
        "last_night_5min_high_ms": 80,
    }


def test_parse_hrv_falls_back_to_flat_payload():
    """Older fixtures and unit-test payloads put fields at the top level."""
    flat = {
        "calendarDate": "2026-05-01",
        "status": "BALANCED",
        "weeklyAvg": 60.0,
        "lastNightAvg": 62.0,
        "lastNight5MinHigh": 80.0,
    }
    row = parse_hrv_nightly(flat)
    assert row == {
        "date": "2026-05-01",
        "status": "BALANCED",
        "weekly_avg_ms": 60.0,
        "last_night_avg_ms": 62.0,
        "last_night_5min_high_ms": 80.0,
    }
