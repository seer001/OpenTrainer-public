"""Versioned, full-stream activity-intensity analysis.

The module is deliberately pure: source adapters own units, repositories own
SQL, and this module owns basis eligibility, zone boundaries, movement-state
classification, and duration integration.  Presentation sampling must happen
after these functions have seen the complete record stream.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

from opentrainer.analysis import constants as C

type BasisState = Literal["available", "missing", "stale_basis"]
type MovementState = Literal["running", "walking", "stopped", "unknown"]

_UNUSABLE_QUALITIES = frozenset({"low", "insufficient", "invalid", "stale", "failed"})


@dataclass(frozen=True)
class BasisCandidate:
    """One dated, sport-owned candidate for an intensity basis.

    ``priority`` is ascending and intentionally dominates recency.  This lets
    an effective manual profile outrank a newer source estimate while still
    choosing the newest row within one source tier.
    """

    kind: str
    sport: str | None
    value: float | None
    unit: str | None
    source_date: date
    method: str
    quality: str | None = None
    max_age_days: int | None = None
    priority: int = 100
    source_id: int | None = None
    cutpoints: tuple[float, ...] = ()
    normalized_legacy_input: bool = False


@dataclass(frozen=True)
class ResolvedBasis:
    state: BasisState
    candidate: BasisCandidate | None
    reason: str | None
    age_days: int | None = None


@dataclass(frozen=True)
class ZoneDefinition:
    key: str
    label: str
    semantic_token: str
    lower_bound: float | None
    upper_bound: float | None
    lower_inclusive: bool
    upper_inclusive: bool


@dataclass(frozen=True)
class IntensityRecord:
    timestamp: datetime
    hr: float | None = None
    pace_s_per_km: float | None = None
    power_w: float | None = None
    cadence_spm: float | None = None
    distance_m: float | None = None


@dataclass(frozen=True)
class PointAnnotation:
    timestamp: datetime
    elapsed_s: float
    hr_zone: str | None
    pace_zone: str | None
    power_zone: str | None
    cadence_band: str | None
    movement_state: MovementState
    segment_break_before: bool


@dataclass(frozen=True)
class MetricDurations:
    observed_s: float
    unclassified_s: float
    zone_seconds: dict[str, float]


@dataclass(frozen=True)
class TimelineSummary:
    source_point_count: int
    elapsed_span_s: float
    eligible_duration_s: float
    gap_s: float
    invalid_interval_count: int


@dataclass(frozen=True)
class RunWalkSummary:
    state: Literal["available", "unsupported"]
    running_s: float
    walking_s: float
    stopped_s: float
    unknown_s: float
    gap_s: float
    denominator_s: float
    running_ratio: float | None
    walking_ratio: float | None
    transition_count: int
    classified_coverage: float | None
    reason: str | None = None


@dataclass(frozen=True)
class FullStreamAnalysis:
    points: tuple[PointAnnotation, ...]
    timeline: TimelineSummary
    metrics: dict[str, MetricDurations]
    run_walk: RunWalkSummary
    warnings: tuple[str, ...] = field(default_factory=tuple)


def _finite(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def canonical_hr_cutpoints(values: object) -> tuple[tuple[float, ...], bool]:
    """Return canonical four HR cutpoints and whether a legacy cap was removed.

    Four cutpoints define five half-open zones.  During the v1 compatibility
    window a five-value array is accepted, with its final value interpreted as
    the deprecated terminal cap.  Every other shape is rejected.
    """

    if not isinstance(values, (list, tuple)) or len(values) not in (4, 5):
        raise ValueError("heart-rate zones require four cutpoints or a legacy five-value array")
    parsed = tuple(_finite(value) for value in values)
    if any(value is None or value <= 0 for value in parsed):
        raise ValueError("heart-rate cutpoints must be finite positive numbers")
    cutpoints = tuple(float(value) for value in parsed if value is not None)
    if any(left >= right for left, right in zip(cutpoints, cutpoints[1:], strict=False)):
        raise ValueError("heart-rate cutpoints must ascend")
    legacy = len(cutpoints) == 5
    return cutpoints[:4], legacy


def _candidate_valid(candidate: BasisCandidate) -> bool:
    quality = (candidate.quality or "").strip().lower()
    if quality in _UNUSABLE_QUALITIES:
        return False
    if candidate.cutpoints:
        try:
            canonical_hr_cutpoints(candidate.cutpoints)
        except ValueError:
            return False
        return True
    value = _finite(candidate.value)
    return value is not None and value > 0


def _candidate_sort_key(candidate: BasisCandidate) -> tuple[int, int, int]:
    return (
        candidate.priority,
        -candidate.source_date.toordinal(),
        -(candidate.source_id or 0),
    )


def resolve_basis(
    candidates: list[BasisCandidate] | tuple[BasisCandidate, ...],
    *,
    as_of: date,
) -> ResolvedBasis:
    """Resolve one basis without future leakage or cross-source guesswork."""

    if not candidates:
        return ResolvedBasis("missing", None, "basis_not_provided")
    dated = [candidate for candidate in candidates if candidate.source_date <= as_of]
    if not dated:
        return ResolvedBasis("missing", None, "basis_not_available_as_of_activity")
    valid = [candidate for candidate in dated if _candidate_valid(candidate)]
    if not valid:
        if any((candidate.quality or "").lower() in _UNUSABLE_QUALITIES for candidate in dated):
            reason = "basis_quality_not_usable"
        else:
            reason = "basis_value_invalid"
        return ResolvedBasis("missing", None, reason)

    fresh: list[BasisCandidate] = []
    stale: list[BasisCandidate] = []
    for candidate in valid:
        age = (as_of - candidate.source_date).days
        if candidate.max_age_days is not None and age > candidate.max_age_days:
            stale.append(candidate)
        else:
            fresh.append(candidate)
    if fresh:
        selected = min(fresh, key=_candidate_sort_key)
        return ResolvedBasis(
            "available",
            selected,
            None,
            age_days=(as_of - selected.source_date).days,
        )
    selected = min(stale, key=_candidate_sort_key)
    return ResolvedBasis(
        "stale_basis",
        selected,
        "basis_expired",
        age_days=(as_of - selected.source_date).days,
    )


def _ascending_zones(
    cutpoints: tuple[float, ...],
    labels: tuple[str, ...],
) -> tuple[ZoneDefinition, ...]:
    zones: list[ZoneDefinition] = []
    for index, label in enumerate(labels):
        lower = cutpoints[index - 1] if index > 0 else None
        upper = cutpoints[index] if index < len(cutpoints) else None
        zones.append(
            ZoneDefinition(
                key=f"z{index + 1}",
                label=label,
                semantic_token=f"zone-{index + 1}",
                lower_bound=lower,
                upper_bound=upper,
                lower_inclusive=lower is not None,
                upper_inclusive=False,
            )
        )
    return tuple(zones)


def hr_zones(basis: BasisCandidate, *, cycling: bool) -> tuple[ZoneDefinition, ...]:
    if basis.cutpoints:
        cutpoints, _legacy = canonical_hr_cutpoints(basis.cutpoints)
    else:
        value = _finite(basis.value)
        if value is None or value <= 0:
            return ()
        if basis.kind == "lthr":
            ratios = C.HR_ZONE_PCT_LTHR_CYCLING if cycling else C.HR_ZONE_PCT_LTHR
        elif basis.kind == "max_hr":
            ratios = C.HR_ZONE_PCT_MAX
        else:
            return ()
        cutpoints = tuple(round(value * ratio) for ratio in ratios)
    return _ascending_zones(cutpoints, ("Z1", "Z2", "Z3", "Z4", "Z5"))


def pace_zones(basis: BasisCandidate) -> tuple[ZoneDefinition, ...]:
    threshold = _finite(basis.value)
    if threshold is None or threshold <= 0:
        return ()
    b5, b4, b3, b2 = (round(threshold * ratio, 9) for ratio in C.RUN_PACE_ZONE_RATIOS)
    return (
        ZoneDefinition("z1", "Z1", "zone-1", b2, None, True, False),
        ZoneDefinition("z2", "Z2", "zone-2", b3, b2, True, False),
        ZoneDefinition("z3", "Z3", "zone-3", b4, b3, True, False),
        ZoneDefinition("z4", "Z4", "zone-4", b5, b4, True, False),
        ZoneDefinition("z5", "Z5", "zone-5", None, b5, False, False),
    )


def running_power_zones(basis: BasisCandidate) -> tuple[ZoneDefinition, ...]:
    threshold = _finite(basis.value)
    if threshold is None or threshold <= 0:
        return ()
    cutpoints = tuple(round(threshold * ratio, 9) for ratio in C.RUN_POWER_ZONE_RATIOS)
    return _ascending_zones(cutpoints, ("Z1", "Z2", "Z3", "Z4", "Z5"))


def cycling_power_zones(basis: BasisCandidate) -> tuple[ZoneDefinition, ...]:
    threshold = _finite(basis.value)
    if threshold is None or threshold <= 0:
        return ()
    cutpoints = tuple(round(threshold * ratio, 9) for ratio in C.CYCLING_FTP_ZONE_RATIOS)
    return _ascending_zones(cutpoints, ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6"))


def cadence_zones() -> tuple[ZoneDefinition, ...]:
    return (
        ZoneDefinition("walk", "Walk", "cadence-walk", 1.0, 130.0, True, False),
        ZoneDefinition("low_run", "Low run", "cadence-low-run", 130.0, 160.0, True, False),
        ZoneDefinition("middle_run", "Middle run", "cadence-middle-run", 160.0, 180.0, True, False),
        ZoneDefinition("high_run", "High run", "cadence-high-run", 180.0, None, True, False),
    )


def zone_for_value(value: object, zones: tuple[ZoneDefinition, ...]) -> str | None:
    number = _finite(value)
    if number is None:
        return None
    for zone in zones:
        lower_ok = zone.lower_bound is None or (
            number >= zone.lower_bound if zone.lower_inclusive else number > zone.lower_bound
        )
        upper_ok = zone.upper_bound is None or (
            number <= zone.upper_bound if zone.upper_inclusive else number < zone.upper_bound
        )
        if lower_ok and upper_ok:
            return zone.key
    return None


def _segment_breaks(records: tuple[IntensityRecord, ...]) -> tuple[bool, ...]:
    breaks = [False]
    for previous, current in zip(records, records[1:], strict=False):
        delta = (current.timestamp - previous.timestamp).total_seconds()
        breaks.append(delta <= 0 or delta > C.ACTIVITY_INTENSITY_MAX_GAP_S)
    return tuple(breaks) if records else ()


def _rolling_median(
    records: tuple[IntensityRecord, ...],
    field_name: Literal["cadence_spm", "pace_s_per_km"],
    breaks: tuple[bool, ...],
) -> tuple[float | None, ...]:
    values: list[float | None] = []
    segment_start = 0
    left = 0
    for index, record in enumerate(records):
        if breaks[index]:
            segment_start = index
            left = index
        cutoff = record.timestamp.timestamp() - C.RUN_WALK_MEDIAN_WINDOW_S
        while left < index and (
            left < segment_start or records[left].timestamp.timestamp() < cutoff
        ):
            left += 1
        window: list[float] = []
        for candidate in records[left : index + 1]:
            value = _finite(getattr(candidate, field_name))
            if value is None:
                continue
            if field_name == "pace_s_per_km" and value <= 0:
                continue
            if field_name == "cadence_spm" and value < 0:
                continue
            window.append(value)
        values.append(float(statistics.median(window)) if window else None)
    return tuple(values)


def _stationary_intervals(records: tuple[IntensityRecord, ...]) -> tuple[bool, ...]:
    stationary = [False] * len(records)
    for index, (current, following) in enumerate(zip(records, records[1:], strict=False)):
        delta_t = (following.timestamp - current.timestamp).total_seconds()
        first = _finite(current.distance_m)
        second = _finite(following.distance_m)
        stationary[index] = bool(
            0 < delta_t <= C.ACTIVITY_INTENSITY_MAX_GAP_S
            and first is not None
            and second is not None
            and second - first <= 0.5
        )
    return tuple(stationary)


def classify_movement(
    records: tuple[IntensityRecord, ...],
    *,
    sport: str,
    cadence_reliable: bool = True,
) -> tuple[tuple[MovementState, ...], int]:
    """Classify run/walk state with rolling medians and asymmetric hysteresis.

    A source adapter must attest cadence's canonical full-steps/minute
    semantics before it influences movement state.  When provenance is
    unverified, pace may still identify strong running evidence, but low raw
    cadence must not turn legacy half-cadence streams into walking.
    """

    if sport not in C.RUN_WALK_SPORTS:
        return tuple("unknown" for _ in records), 0
    if not records:
        return (), 0

    breaks = _segment_breaks(records)
    cadences = (
        _rolling_median(records, "cadence_spm", breaks)
        if cadence_reliable
        else (None,) * len(records)
    )
    paces = _rolling_median(records, "pace_s_per_km", breaks)
    stationary = _stationary_intervals(records)
    output: list[MovementState] = []
    state: MovementState = "unknown"
    candidate: Literal["running", "walking"] | None = None
    candidate_since: datetime | None = None
    guard_since: datetime | None = None
    transitions = 0

    for index, record in enumerate(records):
        if breaks[index]:
            state = "unknown"
            candidate = None
            candidate_since = None
            guard_since = None

        cadence = cadences[index]
        pace = paces[index]
        cadence_run = cadence is not None and cadence >= C.RUN_WALK_RUN_CADENCE_SPM
        cadence_walk = cadence is not None and cadence <= C.RUN_WALK_WALK_CADENCE_SPM
        pace_run = pace is not None and pace <= C.RUN_WALK_RUN_PACE_S_PER_KM
        pace_walk = pace is not None and pace >= C.RUN_WALK_WALK_PACE_S_PER_KM
        conflict = (cadence_run and pace_walk) or (cadence_walk and pace_run)
        stopped = bool(
            cadence is not None
            and cadence <= C.RUN_WALK_STOP_CADENCE_SPM
            and (stationary[index] or (pace is not None and pace >= C.RUN_WALK_STOP_PACE_S_PER_KM))
        )

        if stopped:
            state = "stopped"
            candidate = None
            candidate_since = None
            guard_since = None
        elif conflict:
            state = "unknown"
            candidate = None
            candidate_since = None
            guard_since = None
        else:
            evidence: Literal["running", "walking"] | None
            if cadence_run or pace_run:
                evidence = "running"
            elif cadence_walk and pace_walk:
                evidence = "walking"
            else:
                evidence = None

            if evidence is not None:
                guard_since = None
                if state == evidence:
                    candidate = None
                    candidate_since = None
                else:
                    if candidate != evidence:
                        candidate = evidence
                        candidate_since = record.timestamp
                    assert candidate_since is not None
                    held_for = (record.timestamp - candidate_since).total_seconds()
                    if held_for >= C.RUN_WALK_CONFIRM_S:
                        previous = state
                        state = evidence
                        if previous in ("running", "walking") and previous != evidence:
                            transitions += 1
                        candidate = None
                        candidate_since = None
            else:
                candidate = None
                candidate_since = None
                if state in ("running", "walking"):
                    guard_since = guard_since or record.timestamp
                    guarded_for = (record.timestamp - guard_since).total_seconds()
                    if guarded_for > C.RUN_WALK_GUARD_MAX_S:
                        state = "unknown"
                else:
                    state = "unknown"
                    guard_since = None
        output.append(state)
    return tuple(output), transitions


def analyse_full_stream(
    records: tuple[IntensityRecord, ...],
    *,
    sport: str,
    hr: tuple[ZoneDefinition, ...] = (),
    pace: tuple[ZoneDefinition, ...] = (),
    power: tuple[ZoneDefinition, ...] = (),
    cadence_reliable: bool = True,
    cadence_unavailable_reason: str = "cadence_semantics_unverified",
) -> FullStreamAnalysis:
    """Annotate and integrate one complete, ordered activity record stream."""

    if not records:
        unsupported = sport not in C.RUN_WALK_SPORTS
        return FullStreamAnalysis(
            points=(),
            timeline=TimelineSummary(0, 0.0, 0.0, 0.0, 0),
            metrics={
                name: MetricDurations(0.0, 0.0, {zone.key: 0.0 for zone in zones})
                for name, zones in (
                    ("hr", hr),
                    ("pace", pace),
                    ("power", power),
                    ("cadence", cadence_zones()),
                )
            },
            run_walk=RunWalkSummary(
                "unsupported" if unsupported else "available",
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                None,
                None,
                0,
                None,
                "sport_not_supported" if unsupported else "stream_not_provided",
            ),
        )

    breaks = _segment_breaks(records)
    movement, transitions = classify_movement(
        records,
        sport=sport,
        cadence_reliable=cadence_reliable,
    )
    first_timestamp = records[0].timestamp
    cadence_definitions = (
        cadence_zones()
        if sport in C.RUN_WALK_SPORTS and cadence_reliable
        else ()
    )
    points: list[PointAnnotation] = []
    for index, record in enumerate(records):
        pace_value = _finite(record.pace_s_per_km)
        cadence_value = _finite(record.cadence_spm)
        points.append(
            PointAnnotation(
                timestamp=record.timestamp,
                elapsed_s=(record.timestamp - first_timestamp).total_seconds(),
                hr_zone=zone_for_value(record.hr, hr),
                pace_zone=(
                    zone_for_value(pace_value, pace)
                    if pace_value is not None and pace_value > 0
                    else None
                ),
                power_zone=zone_for_value(record.power_w, power),
                cadence_band=(
                    None
                    if movement[index] == "stopped"
                    else zone_for_value(cadence_value, cadence_definitions)
                ),
                movement_state=movement[index],
                segment_break_before=breaks[index],
            )
        )

    zone_sets = {
        "hr": hr,
        "pace": pace,
        "power": power,
        "cadence": cadence_definitions,
    }
    zone_seconds = {
        name: {zone.key: 0.0 for zone in definitions} for name, definitions in zone_sets.items()
    }
    observed = {name: 0.0 for name in zone_sets}
    unclassified = {name: 0.0 for name in zone_sets}
    movement_seconds: dict[MovementState, float] = {
        "running": 0.0,
        "walking": 0.0,
        "stopped": 0.0,
        "unknown": 0.0,
    }
    eligible = 0.0
    gap = 0.0
    invalid_count = 0

    for index, (current, following) in enumerate(zip(records, records[1:], strict=False)):
        delta = (following.timestamp - current.timestamp).total_seconds()
        if delta <= 0:
            invalid_count += 1
            continue
        if delta > C.ACTIVITY_INTENSITY_MAX_GAP_S:
            gap += delta
            continue
        eligible += delta
        movement_seconds[movement[index]] += delta
        raw_values = {
            "hr": _finite(current.hr),
            "pace": _finite(current.pace_s_per_km),
            "power": _finite(current.power_w),
            "cadence": _finite(current.cadence_spm),
        }
        point_zones = {
            "hr": points[index].hr_zone,
            "pace": points[index].pace_zone,
            "power": points[index].power_zone,
            "cadence": points[index].cadence_band,
        }
        for name, raw_value in raw_values.items():
            valid_value = raw_value is not None and not (name == "pace" and raw_value <= 0)
            if not valid_value:
                continue
            observed[name] += delta
            zone = point_zones[name]
            if zone is None:
                unclassified[name] += delta
            else:
                zone_seconds[name][zone] += delta

    denominator = movement_seconds["running"] + movement_seconds["walking"]
    classified = denominator + movement_seconds["stopped"]
    run_walk_supported = sport in C.RUN_WALK_SPORTS
    coverage = classified / eligible if eligible > 0 and run_walk_supported else None
    coverage_partial = bool(
        run_walk_supported
        and coverage is not None
        and coverage < C.ACTIVITY_INTENSITY_PARTIAL_COVERAGE
    )
    ratios_available = bool(
        run_walk_supported
        and cadence_reliable
        and not coverage_partial
        and denominator > 0
    )
    if not run_walk_supported:
        run_walk_reason = "sport_not_supported"
    elif not cadence_reliable:
        run_walk_reason = cadence_unavailable_reason
    elif coverage_partial:
        run_walk_reason = "classified_coverage_below_threshold"
    elif denominator <= 0:
        run_walk_reason = "no_classified_movement"
    else:
        run_walk_reason = None

    warnings: list[str] = []
    if coverage_partial:
        warnings.append("run_walk_coverage_partial")
    if run_walk_supported and not cadence_reliable:
        warnings.append(cadence_unavailable_reason)
    if invalid_count:
        warnings.append("non_increasing_timestamps_ignored")
    if gap:
        warnings.append("stream_gaps_not_interpolated")

    span = max((records[-1].timestamp - first_timestamp).total_seconds(), 0.0)
    return FullStreamAnalysis(
        points=tuple(points),
        timeline=TimelineSummary(len(records), span, eligible, gap, invalid_count),
        metrics={
            name: MetricDurations(observed[name], unclassified[name], zone_seconds[name])
            for name in zone_sets
        },
        run_walk=RunWalkSummary(
            "available" if run_walk_supported else "unsupported",
            movement_seconds["running"] if run_walk_supported else 0.0,
            movement_seconds["walking"] if run_walk_supported else 0.0,
            movement_seconds["stopped"] if run_walk_supported else 0.0,
            movement_seconds["unknown"] if run_walk_supported else 0.0,
            gap,
            denominator if run_walk_supported else 0.0,
            movement_seconds["running"] / denominator if ratios_available else None,
            movement_seconds["walking"] / denominator if ratios_available else None,
            transitions if run_walk_supported else 0,
            coverage,
            run_walk_reason,
        ),
        warnings=tuple(warnings),
    )
