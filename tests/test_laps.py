"""Lap classification invariants."""

from opentrainer.laps import (
    MIN_CANONICAL_LAP_DISTANCE_M,
    MIN_CANONICAL_LAP_DURATION_S,
    classify_lap,
    effective_lap_classification,
    lap_projection_values,
)


def test_zero_distance_and_short_events_are_not_canonical() -> None:
    assert classify_lap(duration_s=30, distance_m=0).quality_flag == "zero_distance"
    assert not classify_lap(duration_s=30, distance_m=0).is_canonical
    assert (
        classify_lap(
            duration_s=MIN_CANONICAL_LAP_DURATION_S - 0.1,
            distance_m=100,
        ).quality_flag
        == "short_event"
    )
    assert (
        classify_lap(
            duration_s=30,
            distance_m=MIN_CANONICAL_LAP_DISTANCE_M - 0.1,
        ).quality_flag
        == "short_event"
    )


def test_legacy_row_is_promoted_only_with_meaningful_numeric_evidence() -> None:
    valid = effective_lap_classification(
        duration_s=60,
        distance_m=200,
        lap_kind="unknown",
        quality_flag="legacy_unclassified",
        is_canonical=1,
    )
    assert (valid.lap_kind, valid.quality_flag, valid.is_canonical) == (
        "lap",
        "ok",
        True,
    )

    missing = effective_lap_classification(
        duration_s=60,
        distance_m=None,
        lap_kind="unknown",
        quality_flag="legacy_unclassified",
        is_canonical=1,
    )
    assert (missing.lap_kind, missing.quality_flag, missing.is_canonical) == (
        "event",
        "missing_distance",
        False,
    )


def test_projection_adds_source_key_and_preserves_noncanonical_decision() -> None:
    projected = lap_projection_values(
        {"lap_index": 7, "duration_s": 1, "distance_m": 2},
        default_source="fit_usb",
    )
    assert projected["source"] == "fit_usb"
    assert projected["source_lap_key"] == "lap:7"
    assert projected["lap_kind"] == "event"
    assert projected["quality_flag"] == "short_event"
    assert projected["is_canonical"] == 0
