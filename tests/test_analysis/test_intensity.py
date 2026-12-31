"""Boundary and full-stream tests for the activity-intensity formula owner."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from opentrainer.analysis import constants as C
from opentrainer.analysis.intensity import (
    BasisCandidate,
    IntensityRecord,
    analyse_full_stream,
    cadence_zones,
    canonical_hr_cutpoints,
    classify_movement,
    cycling_power_zones,
    hr_zones,
    pace_zones,
    resolve_basis,
    running_power_zones,
    zone_for_value,
)


def _candidate(**overrides: object) -> BasisCandidate:
    values: dict[str, object] = {
        "kind": "lthr",
        "sport": "running",
        "value": 170.0,
        "unit": "bpm",
        "source_date": date(2026, 1, 1),
        "method": "garmin",
        "quality": "ok",
        "max_age_days": 180,
        "priority": 30,
        "source_id": 1,
    }
    values.update(overrides)
    return BasisCandidate(**values)  # type: ignore[arg-type]


def _record(second: int, **values: float | None) -> IntensityRecord:
    return IntensityRecord(
        timestamp=datetime(2026, 1, 10, tzinfo=UTC) + timedelta(seconds=second),
        **values,
    )


def test_hr_cutpoints_accept_four_and_normalize_legacy_five() -> None:
    assert canonical_hr_cutpoints([120, 140, 155, 170]) == (
        (120.0, 140.0, 155.0, 170.0),
        False,
    )
    assert canonical_hr_cutpoints([120, 140, 155, 170, 190]) == (
        (120.0, 140.0, 155.0, 170.0),
        True,
    )


@pytest.mark.parametrize(
    "values",
    [[], [120], [120, 140, 155], [120, 140, 155, 170, 190, 200], [120, 120, 155, 170]],
)
def test_hr_cutpoints_reject_noncanonical_shapes(values: list[int]) -> None:
    with pytest.raises(ValueError):
        canonical_hr_cutpoints(values)


def test_basis_resolution_filters_future_and_uses_fresh_fallback() -> None:
    future_manual = _candidate(
        kind="manual_hr_cutpoints",
        value=None,
        cutpoints=(120.0, 140.0, 155.0, 170.0),
        source_date=date(2026, 1, 11),
        priority=10,
    )
    stale_lthr = _candidate(source_date=date(2025, 1, 1), priority=20)
    current_max = _candidate(
        kind="max_hr",
        value=190.0,
        source_date=date(2025, 12, 1),
        max_age_days=None,
        priority=40,
    )

    resolved = resolve_basis(
        [future_manual, stale_lthr, current_max],
        as_of=date(2026, 1, 10),
    )

    assert resolved.state == "available"
    assert resolved.candidate == current_max
    assert resolved.age_days == 40


def test_basis_resolution_reports_future_stale_invalid_and_zero_separately() -> None:
    future = resolve_basis(
        [_candidate(source_date=date(2026, 1, 11))],
        as_of=date(2026, 1, 10),
    )
    stale = resolve_basis(
        [_candidate(source_date=date(2025, 1, 1), max_age_days=180)],
        as_of=date(2026, 1, 10),
    )
    zero = resolve_basis(
        [_candidate(value=0.0)],
        as_of=date(2026, 1, 10),
    )

    assert (future.state, future.reason) == (
        "missing",
        "basis_not_available_as_of_activity",
    )
    assert (stale.state, stale.reason) == ("stale_basis", "basis_expired")
    assert (zero.state, zero.reason) == ("missing", "basis_value_invalid")


def test_hr_and_power_boundaries_are_half_open_without_holes() -> None:
    hr = hr_zones(_candidate(value=100.0), cycling=False)
    assert [zone_for_value(value, hr) for value in (84.9, 85, 89, 94, 99, 220)] == [
        "z1",
        "z2",
        "z3",
        "z4",
        "z5",
        "z5",
    ]

    run_power = running_power_zones(_candidate(value=200.0, kind="running_threshold_power"))
    assert [zone_for_value(value, run_power) for value in (159.9, 160, 180, 200, 230)] == [
        "z1",
        "z2",
        "z3",
        "z4",
        "z5",
    ]

    bike_power = cycling_power_zones(_candidate(value=200.0, kind="cycling_ftp"))
    assert [zone_for_value(value, bike_power) for value in (109.9, 110, 150, 180, 210, 240)] == [
        "z1",
        "z2",
        "z3",
        "z4",
        "z5",
        "z6",
    ]


def test_pace_boundaries_keep_the_inverse_scale_explicit() -> None:
    zones = pace_zones(_candidate(value=300.0, kind="threshold_pace", unit="s_per_km"))

    assert [zone_for_value(value, zones) for value in (296.9, 297, 318, 342, 387, 600)] == [
        "z5",
        "z4",
        "z3",
        "z2",
        "z1",
        "z1",
    ]


def test_cadence_bands_are_descriptive_and_zero_is_not_missing() -> None:
    zones = cadence_zones()
    assert [zone_for_value(value, zones) for value in (0, 1, 129, 130, 159, 160, 179, 180)] == [
        None,
        "walk",
        "walk",
        "low_run",
        "low_run",
        "middle_run",
        "middle_run",
        "high_run",
    ]


def test_full_stream_uses_left_samples_ignores_terminal_and_separates_gap() -> None:
    zones = hr_zones(_candidate(value=100.0), cycling=False)
    records = (
        _record(0, hr=80, cadence_spm=0, pace_s_per_km=None, distance_m=0),
        _record(1, hr=90, cadence_spm=0, pace_s_per_km=None, distance_m=0),
        _record(5, hr=90, cadence_spm=170, pace_s_per_km=300, distance_m=10),
        _record(6, hr=220, cadence_spm=170, pace_s_per_km=300, distance_m=14),
    )

    result = analyse_full_stream(records, sport="running", hr=zones)

    assert result.timeline.source_point_count == 4
    assert result.timeline.eligible_duration_s == 2
    assert result.timeline.gap_s == 4
    assert result.metrics["hr"].zone_seconds == {
        "z1": 1.0,
        "z2": 0.0,
        "z3": 1.0,
        "z4": 0.0,
        "z5": 0.0,
    }
    assert result.points[2].segment_break_before is True
    # The last HR sample has no following interval and contributes no duration.
    assert result.metrics["hr"].observed_s == 2


def test_run_walk_needs_sustained_evidence_and_resets_across_a_gap() -> None:
    records = tuple(
        _record(second, cadence_spm=170, pace_s_per_km=400, distance_m=second * 3)
        for second in range(7)
    ) + (_record(12, cadence_spm=170, pace_s_per_km=400, distance_m=36),)

    states, transitions = classify_movement(records, sport="running")

    assert states[:5] == ("unknown",) * 5
    assert states[5:7] == ("running", "running")
    assert states[-1] == "unknown"
    assert transitions == 0


def test_partial_run_walk_coverage_suppresses_misleading_ratios() -> None:
    records = tuple(
        _record(
            second,
            cadence_spm=88,
            pace_s_per_km=360 if second < 20 else 600,
            distance_m=second * 2,
        )
        for second in range(40)
    )

    result = analyse_full_stream(records, sport="running")

    assert result.run_walk.walking_s > 0
    assert result.run_walk.unknown_s > result.run_walk.walking_s
    assert result.run_walk.classified_coverage is not None
    assert result.run_walk.classified_coverage < C.ACTIVITY_INTENSITY_PARTIAL_COVERAGE
    assert result.run_walk.running_ratio is None
    assert result.run_walk.walking_ratio is None
    assert result.run_walk.reason == "classified_coverage_below_threshold"
    assert "run_walk_coverage_partial" in result.warnings


def test_unverified_cadence_cannot_turn_half_cadence_into_walking() -> None:
    records = tuple(
        _record(second, cadence_spm=88, pace_s_per_km=360, distance_m=second * 3)
        for second in range(12)
    )

    result = analyse_full_stream(
        records,
        sport="running",
        cadence_reliable=False,
    )

    assert result.run_walk.running_s > 0
    assert result.run_walk.walking_s == 0
    assert result.run_walk.running_ratio is None
    assert result.run_walk.walking_ratio is None
    assert result.run_walk.reason == "cadence_semantics_unverified"
    assert result.metrics["cadence"].zone_seconds == {}
    assert "cadence_semantics_unverified" in result.warnings


def test_non_walkable_sport_is_typed_unsupported_not_zero_ratio() -> None:
    records = (_record(0, cadence_spm=90), _record(1, cadence_spm=90))

    result = analyse_full_stream(records, sport="cycling")

    assert result.run_walk.state == "unsupported"
    assert result.run_walk.running_ratio is None
    assert all(point.movement_state == "unknown" for point in result.points)
    assert result.metrics["cadence"].zone_seconds == {}


def test_algorithm_versions_are_registered() -> None:
    assert C.ALGORITHM_VERSIONS["activity_intensity"] == C.ACTIVITY_INTENSITY_ALGORITHM_VERSION
    assert C.ALGORITHM_VERSIONS["run_walk"] == C.RUN_WALK_CLASSIFIER_VERSION
