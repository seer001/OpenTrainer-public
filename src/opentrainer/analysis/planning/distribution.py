"""Intensity distribution — the contract the old generator declared but never kept.

`Phase.intensity_dist` was stored, served to the interface, and ignored by the
scheduler. Nothing recomputed what a week actually contained, so a phase could
advertise 15% hard while prescribing 44% and no test could see the gap.

Here the distribution is a measurable property of a set of sessions. `verify`
turns it into an acceptance condition (ADR-0012 §2).

Warm-up and cool-down count as z1. A 54-minute VO2 session is not 54 minutes of
z3 — it is roughly 15 + 29 + 10, and only the middle 29 belong to z3. Charging
the whole session to its hardest zone is how a plan silently doubles its own
hard-time target.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

ZONES = ("z1", "z2", "z3")

# Three-zone home of every workout type in the library. z1 is below the first
# threshold, z2 between thresholds, z3 above the second.
ZONE_BY_TYPE: dict[str, str] = {
    "recovery": "z1",
    "easy": "z1",
    "long": "z1",
    "endurance": "z1",
    "marathon_pace": "z2",
    "tempo": "z2",
    "cruise": "z2",
    "sweetspot": "z2",
    "threshold": "z2",
    "vo2": "z3",
    "reps": "z3",
    "climb": "z3",
    "race": "z3",
}


def zone_of(workout_type: str) -> str | None:
    """Three-zone home of a workout type; None for rest (which occupies no zone)."""
    if workout_type == "rest":
        return None
    return ZONE_BY_TYPE.get(workout_type, "z1")


def zone_minutes(
    workout_type: str,
    duration_s: float,
    *,
    warmup_min: float = 0.0,
    cooldown_min: float = 0.0,
) -> dict[str, float]:
    """Split one session's minutes across the three zones.

    The warm-up and cool-down are z1 regardless of what the main set is.
    """
    out = {zone: 0.0 for zone in ZONES}
    total_min = max(0.0, float(duration_s) / 60.0)
    if total_min <= 0:
        return out
    zone = zone_of(workout_type)
    if zone is None:
        return out
    easy_bookends = max(0.0, float(warmup_min)) + max(0.0, float(cooldown_min))
    if zone == "z1" or easy_bookends <= 0:
        out[zone] += total_min
        return out
    # Bookends can only consume what the session actually contains.
    easy_bookends = min(easy_bookends, total_min)
    out["z1"] += easy_bookends
    out[zone] += total_min - easy_bookends
    return out


def _session_zone_minutes(session: object) -> dict[str, float]:
    prescription = getattr(session, "prescription", None) or {}
    out = zone_minutes(
        getattr(session, "workout_type", "rest"),
        getattr(session, "target_duration_s", 0.0),
        warmup_min=float(prescription.get("warmup_min", 0.0) or 0.0),
        cooldown_min=float(prescription.get("cooldown_min", 0.0) or 0.0),
    )
    # Strides are real high-intensity minutes inside an otherwise easy session.
    # Leaving them in z1 would understate hard time exactly where the plan chose
    # to deliver a small dose rather than skip it.
    strides = float(prescription.get("strides_min", 0.0) or 0.0)
    if strides > 0 and out["z1"] > 0:
        moved = min(strides, out["z1"])
        out["z1"] -= moved
        out["z3"] += moved
    return out


def totals(sessions: Iterable[object]) -> dict[str, float]:
    """Minutes per zone across a set of sessions."""
    out = {zone: 0.0 for zone in ZONES}
    for session in sessions:
        for zone, minutes in _session_zone_minutes(session).items():
            out[zone] += minutes
    return out


def shares(sessions: Iterable[object]) -> dict[str, float]:
    """Fraction of training time per zone; all zeros when nothing was scheduled."""
    minutes = totals(sessions)
    total = sum(minutes.values())
    if total <= 0:
        return {zone: 0.0 for zone in ZONES}
    return {zone: value / total for zone, value in minutes.items()}


@dataclass(frozen=True)
class DistributionCheck:
    actual: dict[str, float]
    target: dict[str, float]
    deviation: dict[str, float]  # actual - target, per zone
    within_tolerance: bool
    worst_zone: str | None


def verify(
    sessions: Iterable[object],
    target: Mapping[str, float],
    *,
    tolerance: float,
) -> DistributionCheck:
    """Compare a scheduled week against its phase's distribution target.

    An empty week is reported as out of tolerance rather than trivially passing —
    scheduling nothing is not a way to satisfy an intensity target.
    """
    actual = shares(sessions)
    goal = {zone: float(target.get(zone, 0.0)) for zone in ZONES}
    deviation = {zone: actual[zone] - goal[zone] for zone in ZONES}
    if sum(actual.values()) <= 0:
        return DistributionCheck(actual, goal, deviation, False, None)
    worst = max(ZONES, key=lambda zone: abs(deviation[zone]))
    # The contract is "within tolerance", inclusive. Shares are ratios of summed
    # floats, so a deviation that is exactly the tolerance lands a few ulps either
    # side of it; without the epsilon a week passes or fails on rounding noise.
    limit = tolerance + 1e-9
    return DistributionCheck(
        actual=actual,
        target=goal,
        deviation=deviation,
        within_tolerance=all(abs(value) <= limit for value in deviation.values()),
        worst_zone=worst if abs(deviation[worst]) > limit else None,
    )
