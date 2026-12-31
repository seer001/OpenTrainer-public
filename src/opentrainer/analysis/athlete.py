"""Athlete-profile resolution with auto-derivation fallbacks.

Pure on its inputs (DataFrames + config) so it is unit-testable. Used to supply
TRIMP with max HR, gender, and a per-date resting-HR lookup.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from opentrainer.analysis import constants as C
from opentrainer.analysis.intensity import canonical_hr_cutpoints
from opentrainer.config import AthleteConfig


@dataclass(frozen=True)
class AthleteProfile:
    max_hr: int
    gender: str  # "male" | "female"
    resting_hr_default: int  # scalar fallback when a date has no wellness rest HR
    birth_year: int | None = None
    hr_zone_bounds: tuple[float, ...] | None = None  # Z1..Z4 upper bounds (bpm)
    hr_zone_source: str = "max_hr"  # "config" | "lthr" | "max_hr"
    hr_zone_bounds_cycling: tuple[float, ...] | None = None  # cycle-sport bounds
    hr_zone_source_cycling: str = "global"  # "config" | "lthr" | "global"


def derive_max_hr(
    activities: pd.DataFrame,
    configured: int | None,
    birth_year: int | None = None,
    today: date | None = None,
) -> int:
    """config → observed max across activities → 220-age → fallback (190)."""
    if configured is not None:
        return int(configured)
    if "max_hr" in activities and not activities["max_hr"].dropna().empty:
        return int(activities["max_hr"].dropna().max())
    if birth_year is not None:
        ref = today or date.today()
        return 220 - (ref.year - birth_year)
    return C.FALLBACK_MAX_HR


def derive_resting_hr_series(wellness: pd.DataFrame) -> pd.Series:
    """date -> resting HR, gap-filled (28-day rolling median, then ffill/bfill).

    Index is `date` objects so it can be `.map`-ed against activities' local_date.
    """
    if wellness.empty or "resting_hr" not in wellness:
        return pd.Series(dtype="float64")
    s = (
        wellness[["date", "resting_hr"]]
        .dropna(subset=["date"])
        .drop_duplicates(subset=["date"])
        .set_index("date")["resting_hr"]
        .sort_index()
        .astype("float64")
    )
    filled = s.fillna(s.rolling(28, min_periods=1).median())
    filled = filled.ffill().bfill()
    return filled


def derive_hr_zone_bounds(
    configured: tuple[int, ...] | None,
    lthr_bpm: float | None,
    max_hr: float,
) -> tuple[tuple[float, ...], str]:
    """Z1..Z4 upper bounds (bpm) + source: config → LTHR % bands → % max HR.

    Per-activity stored Garmin zone rows still win where they exist; this is
    the fallback for activities (and pages) without stored zones.
    """
    if configured:
        cutpoints, _legacy = canonical_hr_cutpoints(configured)
        return cutpoints, "config"
    if lthr_bpm is not None and lthr_bpm > 0:
        return tuple(round(p * lthr_bpm) for p in C.HR_ZONE_PCT_LTHR), "lthr"
    return tuple(round(p * max_hr) for p in C.HR_ZONE_PCT_MAX), "max_hr"


def derive_hr_zone_bounds_cycling(
    configured: tuple[int, ...] | None,
    cycling_lthr_bpm: float | None,
    run_bounds: tuple[float, ...],
) -> tuple[tuple[float, ...], str]:
    """Cycling Z1..Z4 upper bounds + source: config → cycling-LTHR % → global.

    Cycling LTHR typically sits 5-10 bpm below running LTHR, so run-derived
    bounds systematically inflate ride intensity. Falls back to the run/global
    bounds when no cycling threshold is known.
    """
    if configured:
        cutpoints, _legacy = canonical_hr_cutpoints(configured)
        return cutpoints, "config"
    if cycling_lthr_bpm is not None and cycling_lthr_bpm > 0:
        return (
            tuple(round(p * cycling_lthr_bpm) for p in C.HR_ZONE_PCT_LTHR_CYCLING),
            "lthr",
        )
    return run_bounds, "global"


def zone_bounds_for(profile: AthleteProfile, sport: str | None) -> tuple[tuple[float, ...], str]:
    """(zone bounds, source key) for a sport: cycle sports get cycling bounds.

    Source keys: run sports → "config"|"lthr"|"max_hr"; cycle sports →
    "cycling_config"|"cycling_lthr"|"global" (global = run bounds reused).
    """
    if sport in C.CYCLE_SPORTS and profile.hr_zone_bounds_cycling:
        src = profile.hr_zone_source_cycling
        if src != "global":
            src = f"cycling_{src}"
        return profile.hr_zone_bounds_cycling, src
    return profile.hr_zone_bounds or (), profile.hr_zone_source


def derive_weight_series(weight_log: pd.DataFrame) -> pd.Series:
    """date -> body mass (kg), gap-filled (ffill then bfill).

    Index is `date` objects so it can be `.map`-ed against activities' local_date
    (mirrors derive_resting_hr_series). Empty Series when no weight logged.
    """
    if weight_log.empty or "weight_kg" not in weight_log:
        return pd.Series(dtype="float64")
    s = (
        weight_log[["date", "weight_kg"]]
        .dropna(subset=["date"])
        .drop_duplicates(subset=["date"])
        .set_index("date")["weight_kg"]
        .sort_index()
        .astype("float64")
    )
    return s.ffill().bfill()


def resolve_profile(
    activities: pd.DataFrame,
    wellness: pd.DataFrame,
    configured: AthleteConfig | None,
    today: date | None = None,
    lthr_bpm: float | None = None,
    cycling_lthr_bpm: float | None = None,
) -> AthleteProfile:
    """Merge config with auto-derivation. Gender defaults to male.

    `lthr_bpm` (latest non-null Garmin RUN LTHR, if any) feeds the HR-zone
    bands; `cycling_lthr_bpm` likewise for the cycling bounds.
    """
    cfg = configured or AthleteConfig()
    max_hr = derive_max_hr(activities, cfg.max_hr, cfg.birth_year, today)
    gender = cfg.gender or C.DEFAULT_GENDER
    zone_bounds, zone_source = derive_hr_zone_bounds(cfg.hr_zones, lthr_bpm, max_hr)
    cyc_bounds, cyc_source = derive_hr_zone_bounds_cycling(
        cfg.hr_zones_cycling, cycling_lthr_bpm, zone_bounds
    )

    has_rest = (
        wellness is not None
        and "resting_hr" in wellness
        and not wellness["resting_hr"].dropna().empty
    )
    if cfg.resting_hr is not None:
        rest_default = int(cfg.resting_hr)
    elif has_rest:
        rest_default = int(np.nanmedian(wellness["resting_hr"].dropna()))
    else:
        rest_default = C.FALLBACK_RESTING_HR

    return AthleteProfile(
        max_hr=max_hr,
        gender=gender,
        resting_hr_default=rest_default,
        birth_year=cfg.birth_year,
        hr_zone_bounds=zone_bounds,
        hr_zone_source=zone_source,
        hr_zone_bounds_cycling=cyc_bounds,
        hr_zone_source_cycling=cyc_source,
    )
