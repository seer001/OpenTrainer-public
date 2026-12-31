"""TDD contract tests for Recovery v2 provenance and context."""

from __future__ import annotations

from datetime import date

import pandas as pd

from opentrainer.analysis import metrics

AS_OF = date(2026, 6, 10)


def _wellness() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": [AS_OF],
            "resting_hr": [48.0],
            "sleep_score": [82.0],
            "sleep_duration_s": [27_000.0],
        }
    )


def _hrv() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": [AS_OF],
            "last_night_avg_ms": [62.0],
            "weekly_avg_ms": [60.0],
        }
    )


def _load() -> pd.DataFrame:
    return pd.DataFrame({"atl": [35.0]}, index=pd.to_datetime([AS_OF]))


def test_recovery_v2_requires_two_fresh_physiological_components() -> None:
    wellness = _wellness().drop(columns=["sleep_score", "sleep_duration_s"])
    result = metrics.recovery_status(
        wellness,
        pd.DataFrame(),
        _load(),
        as_of=AS_OF,
    )
    assert result.score is None
    assert result.light == "unknown"
    assert set(result.components) == {"rhr", "atl"}
    assert "physiological_minimum" in result.missing_reasons
    assert result.freshness["rhr"] == "current"
    assert "hrv:missing" in result.missing_reasons


def test_all_sleep_null_fixture_never_imputes_zero_or_a_red_sleep_signal() -> None:
    wellness = pd.DataFrame(
        {
            "date": [AS_OF],
            "resting_hr": [48.0],
            "sleep_score": [None],
            "sleep_duration_s": [None],
            "sleep_deep_s": [None],
            "sleep_light_s": [None],
            "sleep_rem_s": [None],
        }
    )

    result = metrics.recovery_status(
        wellness,
        _hrv(),
        _load(),
        as_of=AS_OF,
    )

    assert "sleep" not in result.components
    assert result.freshness["sleep"] == "missing"
    assert "sleep:missing_value" in result.missing_reasons
    assert result.score is not None and result.score > 0
    assert result.light != "red"


def test_recovery_v2_returns_component_dates_and_freshness() -> None:
    result = metrics.recovery_status(_wellness(), _hrv(), _load(), as_of=AS_OF)
    assert result.score is not None
    assert result.light == "green"
    assert result.source_dates["rhr"] == AS_OF
    assert result.source_dates["hrv"] == AS_OF
    assert result.source_dates["sleep"] == AS_OF
    assert result.source_dates["atl"] == AS_OF
    assert all(result.freshness[key] == "current" for key in result.source_dates)
    assert result.missing_reasons == ()


def test_recovery_v2_omits_subjective_values_instead_of_imputing_them() -> None:
    notes = pd.DataFrame(
        {
            "date": [AS_OF],
            "mental_state": [None],
            "fatigue": [4],
            "stress": [None],
            "soreness": [2],
            "note": ["legs heavy"],
        }
    )
    result = metrics.recovery_status(
        _wellness(),
        _hrv(),
        _load(),
        as_of=AS_OF,
        daily_notes=notes,
    )
    assert result.subjective == {"fatigue": 4.0, "soreness": 2.0}
    assert "mental_state" not in result.subjective
    assert "stress" not in result.subjective
    assert set(result.components) == {"rhr", "hrv", "sleep", "atl"}
    assert 50.0 not in result.subjective.values()


def test_recovery_v2_returns_active_health_event_as_context_only() -> None:
    events = pd.DataFrame(
        [
            {
                "id": 1,
                "event_type": "illness",
                "start_date": date(2026, 6, 8),
                "end_date": None,
                "severity": 3,
                "title": "Cold",
            },
            {
                "id": 2,
                "event_type": "injury",
                "start_date": date(2026, 6, 11),
                "end_date": None,
                "severity": 5,
                "title": "Future injury",
            },
        ]
    )
    result = metrics.recovery_status(
        _wellness(),
        _hrv(),
        _load(),
        as_of=AS_OF,
        health_events=events,
    )
    assert [event["id"] for event in result.active_health_events] == [1]
    assert result.active_health_events[0]["event_type"] == "illness"
    assert result.score is not None  # event context does not manufacture a medical score


def test_recovery_v2_marks_stale_inputs_and_never_returns_fake_neutral() -> None:
    old = date(2026, 6, 1)
    wellness = pd.DataFrame({"date": [old], "resting_hr": [48.0], "sleep_score": [82.0]})
    hrv = pd.DataFrame({"date": [old], "last_night_avg_ms": [62.0], "weekly_avg_ms": [60.0]})
    load = pd.DataFrame({"atl": [35.0]}, index=pd.to_datetime([old]))
    result = metrics.recovery_status(wellness, hrv, load, as_of=AS_OF, max_age_days=1)
    assert result.score is None
    assert result.light == "unknown"
    assert result.components == {}
    stale_reasons = [reason for reason in result.missing_reasons if ":" in reason]
    assert all(reason.endswith(":stale") for reason in stale_reasons)
    assert "physiological_minimum" in result.missing_reasons
    assert set(result.freshness.values()) == {"stale"}
