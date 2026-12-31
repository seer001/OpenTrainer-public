"""Tests for the Phase-B API stream/lap/zone parsers."""

from __future__ import annotations

import pytest

from opentrainer.parsers.activity import (
    parse_api_laps,
    parse_api_streams,
    parse_api_zones,
)

_DETAILS = {
    "metricDescriptors": [
        {"key": "directTimestamp", "metricsIndex": 0},
        {"key": "directHeartRate", "metricsIndex": 1},
        {"key": "directSpeed", "metricsIndex": 2},
        {"key": "directRunCadence", "metricsIndex": 3},
        {"key": "directLatitude", "metricsIndex": 4},
        {"key": "directLongitude", "metricsIndex": 5},
        {"key": "directElevation", "metricsIndex": 6},
        {"key": "directDoubleCadence", "metricsIndex": 7},
    ],
    "activityDetailMetrics": [
        {"metrics": [1_700_000_000_000, 150, 3.3333, 85, 25.0, 121.5, 10.0, 170]},
        {"metrics": [1_700_000_001_000, 152, 0.0, 86, 25.1, 121.6, 11.0, 172]},
        {"metrics": [None, 99, 3.0, 80, 0, 0, 0, 160]},  # no timestamp → skipped
    ],
}


def test_parse_api_streams_maps_descriptors():
    rows = list(parse_api_streams(_DETAILS, sport="running"))
    assert len(rows) == 2  # the no-timestamp row dropped
    r0 = rows[0]
    assert r0["hr"] == 150
    assert r0["pace_s_per_km"] == pytest.approx(1000 / 3.3333, rel=1e-4)
    assert r0["cadence_spm"] == 170
    assert r0["lat"] == 25.0 and r0["lon"] == 121.5
    assert r0["altitude_m"] == 10.0
    assert r0["timestamp"].startswith("2023-11-14")  # epoch ms → ISO UTC
    assert rows[1]["pace_s_per_km"] is None  # zero speed → no pace


def test_parse_api_streams_empty():
    assert list(parse_api_streams({})) == []


def _cadence_payload(**series: object) -> dict[str, object]:
    descriptors = [{"key": "directTimestamp", "metricsIndex": 0}]
    metrics: list[object] = [1_700_000_000_000]
    for index, (key, value) in enumerate(series.items(), start=1):
        descriptors.append({"key": key, "metricsIndex": index})
        metrics.append(value)
    return {
        "metricDescriptors": descriptors,
        "activityDetailMetrics": [{"metrics": metrics}],
    }


def test_running_cadence_prefers_explicit_double_series():
    payload = _cadence_payload(directRunCadence=87, directDoubleCadence=174)
    row = next(parse_api_streams(payload, sport="running"))
    assert row["cadence_spm"] == 174


def test_running_cadence_doubles_stride_series_when_needed():
    payload = _cadence_payload(directRunCadence=87)
    row = next(parse_api_streams(payload, sport="trail_running"))
    assert row["cadence_spm"] == 174


def test_hiking_cadence_uses_the_running_stride_semantics():
    payload = _cadence_payload(directRunCadence=58)
    row = next(parse_api_streams(payload, sport="hiking"))
    assert row["cadence_spm"] == 116


def test_walking_cadence_is_not_doubled():
    payload = _cadence_payload(directRunCadence=109, directDoubleCadence=218)
    row = next(parse_api_streams(payload, sport="walking"))
    assert row["cadence_spm"] == 109


def test_cycling_cadence_prefers_rpm_series():
    payload = _cadence_payload(directRunCadence=45, directBikeCadence=89)
    row = next(parse_api_streams(payload, sport="cycling"))
    assert row["cadence_spm"] == 89


def test_unknown_sport_keeps_conservative_legacy_cadence():
    payload = _cadence_payload(directRunCadence=87, directDoubleCadence=174)
    row = next(parse_api_streams(payload, sport="other"))
    assert row["cadence_spm"] == 87


@pytest.mark.parametrize("value", ["87", True, -1, float("inf"), float("nan")])
def test_invalid_cadence_falls_through_without_string_multiplication(value: object):
    payload = _cadence_payload(directRunCadence=value, directDoubleCadence=None)
    row = next(parse_api_streams(payload, sport="running"))
    assert row["cadence_spm"] is None


def test_parse_api_laps():
    payload = {
        "splits": [
            {"distance": 1000, "duration": 300, "averageHR": 150, "averageSpeed": 3.3333,
             "averagePower": 250},
            {"distance": 1000, "duration": 290, "averageHR": 155, "averageSpeed": 3.45},
        ]
    }
    laps = parse_api_laps(payload)
    assert len(laps) == 2
    assert laps[0]["lap_index"] == 0
    assert laps[0]["distance_m"] == 1000
    assert laps[0]["avg_hr"] == 150
    assert laps[0]["avg_pace_s_per_km"] == pytest.approx(1000 / 3.3333, rel=1e-4)


@pytest.mark.parametrize(
    "payload",
    ({}, {"splits": []}, {"lapDTOs": []}),
)
def test_parse_api_laps_accepts_empty_payload(payload):
    assert parse_api_laps(payload) == []


@pytest.mark.parametrize(
    "payload",
    ([], {"splits": "invalid"}, {"splits": ["invalid"]}),
)
def test_parse_api_laps_rejects_malformed_payload(payload):
    with pytest.raises(ValueError, match="activity laps payload"):
        parse_api_laps(payload)


def test_parse_api_zones():
    payload = [
        {"zoneNumber": 1, "secsInZone": 600, "zoneLowBoundary": 90, "zoneHighBoundary": 110},
        {"zoneNumber": 2, "secsInZone": 1200, "zoneLowBoundary": 110, "zoneHighBoundary": 130},
    ]
    zones = parse_api_zones(payload)
    assert len(zones) == 2
    assert zones[0]["zone_type"] == "hr"
    assert zones[0]["zone_index"] == 1
    assert zones[0]["time_s"] == 600
    assert zones[1]["high_bound"] == 130


def test_streams_keep_the_series_that_were_being_discarded():
    """The details payload carries 26 series; the parser read ten.

    The four here are the ones worth charting, and performance condition has
    no other source at all — it is absent from the activity summary, which is
    why that column had never held a value.
    """
    payload = {
        "metricDescriptors": [
            {"key": "directTimestamp", "metricsIndex": 0},
            {"key": "directHeartRate", "metricsIndex": 1},
            {"key": "directPerformanceCondition", "metricsIndex": 2},
            {"key": "directAvailableStamina", "metricsIndex": 3},
            {"key": "directPotentialStamina", "metricsIndex": 4},
            {"key": "directBodyBattery", "metricsIndex": 5},
        ],
        "activityDetailMetrics": [
            {"metrics": [1779465600000, 120, -1.0, 100.0, 100.0, 33.0]},
            {"metrics": [1779465660000, 150, 0.0, 92.0, 95.0, 30.0]},
            {"metrics": [1779465720000, 155, -2.0, 83.0, 84.0, 24.0]},
        ],
    }
    rows = list(parse_api_streams(payload))

    assert [row["performance_condition"] for row in rows] == [-1.0, 0.0, -2.0]
    assert [row["stamina_available_pct"] for row in rows] == [100.0, 92.0, 83.0]
    assert [row["stamina_potential_pct"] for row in rows] == [100.0, 95.0, 84.0]
    assert [row["body_battery"] for row in rows] == [33.0, 30.0, 24.0]


def test_performance_condition_reduces_to_the_range_garmin_reports():
    """Connect-compatible consumers report this as a range, not one value.

    The synthetic series spans -3 through 0, so both extrema are kept. The
    single-column value is the final reading, matching the activity summary.
    """
    from opentrainer.parsers.activity import summarise_api_streams

    payload = {
        "metricDescriptors": [
            {"key": "directTimestamp", "metricsIndex": 0},
            {"key": "directPerformanceCondition", "metricsIndex": 1},
        ],
        "activityDetailMetrics": [
            {"metrics": [1779465600000, -1.0]},
            {"metrics": [1779465660000, 0.0]},
            {"metrics": [1779465720000, -3.0]},
            {"metrics": [1779465780000, -2.0]},
        ],
    }
    assert summarise_api_streams(payload) == {
        "performance_condition": -2.0,
        "performance_condition_min": -3.0,
        "performance_condition_max": 0.0,
    }


def test_a_stream_without_the_series_reports_nothing_to_write():
    """Fill-only: an absent series must not blank a stored value."""
    from opentrainer.parsers.activity import summarise_api_streams

    assert summarise_api_streams({"metricDescriptors": [], "activityDetailMetrics": []}) == {}
    assert summarise_api_streams(
        {
            "metricDescriptors": [{"key": "directTimestamp", "metricsIndex": 0}],
            "activityDetailMetrics": [{"metrics": [1779465600000]}],
        }
    ) == {}
