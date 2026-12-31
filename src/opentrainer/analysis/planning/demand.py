"""Event -> physiological demand profile (AHP layer L1).

A profile is a SOFT prior over abilities (sums to 1.0), not a rigid energy-system
label. Unknown events fall back to the discipline default; unknown disciplines raise.
"""

from __future__ import annotations

from opentrainer.analysis import constants as C


def demand_profile(discipline: str, event_type: str, normalize: bool = True) -> dict[str, float]:
    """Resolve a demand profile for (discipline, event_type).

    Falls back to (discipline, "_default") for an unknown event. Raises ValueError
    for an unknown discipline. `normalize` re-scales to sum 1.0 (defends edited seeds).
    """
    disciplines = {disc for (disc, _ev) in C.DEMAND_PROFILES}
    if discipline not in disciplines:
        raise ValueError(f"unknown discipline {discipline!r}; known: {sorted(disciplines)}")
    profile = C.DEMAND_PROFILES.get(
        (discipline, event_type), C.DEMAND_PROFILES[(discipline, "_default")]
    )
    if not normalize:
        return dict(profile)
    total = sum(profile.values()) or 1.0
    if abs(total - 1.0) < 1e-9:
        return dict(profile)
    return {k: v / total for k, v in profile.items()}


def dominant_ability(discipline: str, event_type: str) -> str:
    """Highest-weighted ability for the event."""
    p = demand_profile(discipline, event_type)
    return max(p, key=p.__getitem__)
