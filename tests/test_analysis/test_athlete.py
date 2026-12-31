"""Tests for athlete-profile resolution and auto-derivation fallbacks."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from opentrainer.analysis import athlete
from opentrainer.config import AthleteConfig


def _acts(max_hrs):
    return pd.DataFrame({"max_hr": max_hrs, "avg_hr": [120] * len(max_hrs)})


def test_derive_max_hr_prefers_config():
    assert athlete.derive_max_hr(_acts([180, 185]), configured=195) == 195


def test_derive_max_hr_observed_when_no_config():
    assert athlete.derive_max_hr(_acts([180, 188, 175]), configured=None) == 188


def test_derive_max_hr_age_fallback_when_no_data():
    empty = pd.DataFrame({"max_hr": [], "avg_hr": []})
    got = athlete.derive_max_hr(empty, configured=None, birth_year=1990, today=date(2026, 1, 1))
    assert got == 220 - 36


def test_derive_max_hr_final_fallback():
    empty = pd.DataFrame({"max_hr": [], "avg_hr": []})
    assert athlete.derive_max_hr(empty, configured=None) == 190


def test_derive_resting_hr_series_lookup_and_fill():
    wellness = pd.DataFrame(
        {
            "date": [date(2026, 6, 1), date(2026, 6, 2), date(2026, 6, 3)],
            "resting_hr": [48, np.nan, 50],
        }
    )
    s = athlete.derive_resting_hr_series(wellness)
    assert s.loc[date(2026, 6, 1)] == 48
    assert s.loc[date(2026, 6, 3)] == 50
    assert not np.isnan(s.loc[date(2026, 6, 2)])  # gap filled


def test_resolve_profile_defaults_gender_male():
    prof = athlete.resolve_profile(_acts([185]), pd.DataFrame({"date": [], "resting_hr": []}), None)
    assert prof.gender == "male"
    assert prof.max_hr == 185
    assert prof.resting_hr_default == 50  # FALLBACK_RESTING_HR


def test_derive_weight_series_fills_gaps():
    wl = pd.DataFrame(
        {"date": [date(2026, 6, 1), date(2026, 6, 3)], "weight_kg": [70.0, 71.0]}
    )
    s = athlete.derive_weight_series(wl)
    assert s.loc[date(2026, 6, 1)] == 70.0
    assert s.loc[date(2026, 6, 3)] == 71.0


def test_derive_weight_series_empty():
    assert athlete.derive_weight_series(pd.DataFrame()).empty


def test_resolve_profile_honors_config():
    cfg = AthleteConfig(max_hr=192, gender="female", resting_hr=44, birth_year=1995)
    wellness = pd.DataFrame({"date": [date(2026, 6, 1)], "resting_hr": [47]})
    prof = athlete.resolve_profile(_acts([185]), wellness, cfg)
    assert prof.max_hr == 192
    assert prof.gender == "female"
    assert prof.resting_hr_default == 44


def test_derive_hr_zone_bounds_prefers_config():
    bounds, source = athlete.derive_hr_zone_bounds((130, 145, 160, 175), lthr_bpm=170, max_hr=190)
    assert bounds == (130.0, 145.0, 160.0, 175.0)
    assert source == "config"


def test_derive_hr_zone_bounds_from_lthr():
    bounds, source = athlete.derive_hr_zone_bounds(None, lthr_bpm=170, max_hr=190)
    # Friel %LTHR bands: 85/89/94/99% of 170 (banker's rounding: 144.5 -> 144)
    assert bounds == (144, 151, 160, 168)
    assert source == "lthr"


def test_derive_hr_zone_bounds_max_hr_fallback():
    bounds, source = athlete.derive_hr_zone_bounds(None, lthr_bpm=None, max_hr=190)
    assert bounds == (114, 133, 152, 171)
    assert source == "max_hr"


def test_resolve_profile_passes_lthr_to_zones():
    prof = athlete.resolve_profile(
        _acts([185]), pd.DataFrame({"date": [], "resting_hr": []}), None, lthr_bpm=170
    )
    assert prof.hr_zone_source == "lthr"
    assert prof.hr_zone_bounds == (144, 151, 160, 168)


# ----------------------------------------------------------- cycling zone bounds
def test_derive_cycling_bounds_prefers_config():
    bounds, source = athlete.derive_hr_zone_bounds_cycling(
        (110, 135, 150, 165), cycling_lthr_bpm=168, run_bounds=(144, 151, 160, 168)
    )
    assert bounds == (110.0, 135.0, 150.0, 165.0)
    assert source == "config"


def test_derive_cycling_bounds_from_cycling_lthr():
    bounds, source = athlete.derive_hr_zone_bounds_cycling(
        None, cycling_lthr_bpm=168, run_bounds=(144, 151, 160, 168)
    )
    # Friel bike bands (0.81, 0.89, 0.93, 0.99) * 168
    assert bounds == (136, 150, 156, 166)
    assert source == "lthr"


def test_derive_cycling_bounds_global_fallback():
    run_bounds = (149.0, 156.0, 164.0, 173.0)
    bounds, source = athlete.derive_hr_zone_bounds_cycling(None, None, run_bounds)
    assert bounds == run_bounds
    assert source == "global"


def test_resolve_profile_cycling_lthr_to_zones():
    prof = athlete.resolve_profile(
        _acts([185]), pd.DataFrame({"date": [], "resting_hr": []}), None,
        lthr_bpm=170, cycling_lthr_bpm=168,
    )
    assert prof.hr_zone_source_cycling == "lthr"
    assert prof.hr_zone_bounds_cycling == (136, 150, 156, 166)
    # run bounds unaffected
    assert prof.hr_zone_source == "lthr"
    assert prof.hr_zone_bounds == (144, 151, 160, 168)


def test_zone_bounds_for_selects_by_sport():
    prof = athlete.resolve_profile(
        _acts([185]), pd.DataFrame({"date": [], "resting_hr": []}), None,
        lthr_bpm=170, cycling_lthr_bpm=168,
    )
    run_b, run_src = athlete.zone_bounds_for(prof, "running")
    assert run_b == prof.hr_zone_bounds
    assert run_src == "lthr"
    cyc_b, cyc_src = athlete.zone_bounds_for(prof, "indoor_cycling")
    assert cyc_b == prof.hr_zone_bounds_cycling
    assert cyc_src == "cycling_lthr"


def test_zone_bounds_for_global_fallback_source():
    prof = athlete.resolve_profile(
        _acts([185]), pd.DataFrame({"date": [], "resting_hr": []}), None, lthr_bpm=170
    )
    cyc_b, cyc_src = athlete.zone_bounds_for(prof, "road_biking")
    assert cyc_b == prof.hr_zone_bounds  # reuses run bounds
    assert cyc_src == "global"
