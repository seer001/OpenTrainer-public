"""Tests for load & recovery-depth metrics (cluster 3)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from opentrainer.analysis import metrics


def test_ac_ratio_and_band():
    load = pd.DataFrame(
        {"ctl": [50.0, 0.0], "atl": [60.0, 10.0]},
        index=pd.to_datetime(["2026-06-01", "2026-06-02"]),
    )
    ac = metrics.ac_ratio(load)
    assert ac.iloc[0] == pytest.approx(1.2)
    assert np.isnan(ac.iloc[1])  # ctl=0 → undefined
    assert metrics.injury_risk_band(1.2) == "optimal"
    assert metrics.injury_risk_band(0.5) == "detraining"
    assert metrics.injury_risk_band(1.6) == "high_risk"


def test_ac_workload_band_uses_non_medical_labels():
    assert metrics.ac_workload_band(0.5) == "low_load"
    assert metrics.ac_workload_band(1.0) == "balanced"
    assert metrics.ac_workload_band(1.4) == "elevated_load"
    assert metrics.ac_workload_band(1.6) == "high_load"
    assert metrics.ac_workload_band(float("nan")) == "unknown"


def test_easy_trimp_formula():
    # (ATL*(1-λa) - CTL*(1-λc)) / (λc-λa), λa=2/8, λc=2/43
    la, lc = 2 / 8, 2 / 43
    expected = (40 * (1 - la) - 50 * (1 - lc)) / (lc - la)
    assert metrics.easy_trimp(40, 50) == pytest.approx(expected)


def test_relative_trimp():
    trimp_rows = pd.DataFrame({"activity_id": [1, 2], "trimp": [120.0, 60.0]})
    acts = pd.DataFrame({"activity_id": [1, 2], "duration_s": [3600.0, 1800.0]})
    out = metrics.relative_trimp(trimp_rows, acts)
    assert out.set_index("activity_id").loc[1, "rel_trimp"] == pytest.approx(120.0)  # 120/1h
    assert out.set_index("activity_id").loc[2, "rel_trimp"] == pytest.approx(120.0)  # 60/0.5h


def test_recovery_status_green_vs_red():
    well = pd.DataFrame(
        {
            "date": [date(2026, 6, 1)],
            "resting_hr": [44],
            "sleep_score": [90],
            "sleep_duration_s": [8 * 3600],
        }
    )
    hrv = pd.DataFrame(
        {"date": [date(2026, 6, 1)], "last_night_avg_ms": [70.0], "weekly_avg_ms": [60.0]}
    )
    load = pd.DataFrame({"atl": [10.0]}, index=pd.to_datetime(["2026-06-01"]))
    good = metrics.recovery_status(well, hrv, load, as_of=date(2026, 6, 1))
    assert good.light == "green"
    assert set(good.components) == {"rhr", "hrv", "sleep", "atl"}

    well_bad = well.assign(resting_hr=[70], sleep_score=[30], sleep_duration_s=[4 * 3600])
    hrv_bad = hrv.assign(last_night_avg_ms=[40.0])
    load_bad = pd.DataFrame({"atl": [100.0]}, index=pd.to_datetime(["2026-06-01"]))
    bad = metrics.recovery_status(well_bad, hrv_bad, load_bad, as_of=date(2026, 6, 1))
    assert bad.score < good.score
    assert bad.light in {"yellow", "red"}


def test_recovery_status_missing_inputs_is_unknown_not_neutral_50():
    out = metrics.recovery_status(pd.DataFrame(), pd.DataFrame(), pd.DataFrame(),
                                  as_of=date(2026, 6, 1))
    assert out.light == "unknown"
    assert out.score is None
    assert out.components == {}


def test_recovery_status_stale_inputs_are_unknown():
    well = pd.DataFrame(
        {"date": [date(2026, 6, 1)], "resting_hr": [44], "sleep_score": [90]}
    )
    hrv = pd.DataFrame(
        {"date": [date(2026, 6, 1)], "last_night_avg_ms": [70.0], "weekly_avg_ms": [60.0]}
    )
    load = pd.DataFrame({"atl": [10.0]}, index=pd.to_datetime(["2026-06-01"]))
    out = metrics.recovery_status(well, hrv, load, as_of=date(2026, 6, 4))
    assert out.light == "unknown"
    assert out.score is None
    assert out.components == {}


def test_calculated_running_power_needs_weight():
    runs = pd.DataFrame(
        {
            "activity_id": [1, 2],
            "local_date": [date(2026, 6, 1), date(2026, 6, 2)],
            "distance_m": [10000.0, 10000.0],
            "duration_s": [3000.0, 3000.0],
            "elevation_gain_m": [0.0, 0.0],
        }
    )
    weight = pd.Series({date(2026, 6, 1): 70.0})  # only day 1 has weight
    out = metrics.calculated_running_power(runs, weight)
    p1 = out.set_index("activity_id").loc[1, "calc_power_w"]
    p2 = out.set_index("activity_id").loc[2, "calc_power_w"]
    # flat run: P ≈ energy_cost * m * v ; v=10000/3000=3.333 m/s → 0.98*70*3.333≈228.7 W
    assert p1 == pytest.approx(0.98 * 70 * (10000 / 3000), abs=1.0)
    assert np.isnan(p2)  # no weight that day


# ------------------------------------------------------- per-group load metrics
def _acts_sport(rows):
    """rows: list of (activity_id, local_date, sport, distance_m, duration_s)."""
    return pd.DataFrame(
        {
            "activity_id": [r[0] for r in rows],
            "local_date": [r[1] for r in rows],
            "sport": [r[2] for r in rows],
            "distance_m": [r[3] for r in rows],
            "duration_s": [r[4] for r in rows],
        }
    )


def _trimp_rows(rows):
    """rows: list of (activity_id, local_date, trimp)."""
    return pd.DataFrame(
        {
            "activity_id": [r[0] for r in rows],
            "local_date": [r[1] for r in rows],
            "trimp": [r[2] for r in rows],
        }
    )


def test_weekly_group_summary_buckets_by_group():
    acts = _acts_sport(
        [
            (1, date(2026, 1, 5), "running", 10_000.0, 3600.0),
            (2, date(2026, 1, 6), "indoor_cycling", 0.0, 3600.0),
            (3, date(2026, 1, 7), "basketball", 0.0, 1800.0),  # → other
            (4, date(2026, 1, 12), "running", 12_000.0, 4000.0),
        ]
    )
    trimp = _trimp_rows(
        [
            (1, date(2026, 1, 5), 100.0),
            (2, date(2026, 1, 6), 80.0),
            (3, date(2026, 1, 7), 20.0),
            (4, date(2026, 1, 12), 120.0),
        ]
    )
    out = metrics.weekly_group_summary(acts, trimp)
    w1 = out[out["week_end"] == pd.Timestamp("2026-01-11")].set_index("group")
    assert w1.loc["run", "trimp"] == pytest.approx(100.0)
    assert w1.loc["cycle", "trimp"] == pytest.approx(80.0)
    assert w1.loc["other", "trimp"] == pytest.approx(20.0)
    assert w1.loc["run", "distance_km"] == pytest.approx(10.0)
    w2 = out[out["week_end"] == pd.Timestamp("2026-01-18")].set_index("group")
    assert list(w2.index) == ["run"]
    assert w2.loc["run", "count"] == 1


def test_weekly_group_summary_totals_match_weekly_summary():
    acts = _acts_sport(
        [
            (1, date(2026, 1, 5), "running", 10_000.0, 3600.0),
            (2, date(2026, 1, 6), "hiking", 6_000.0, 7200.0),
            (3, date(2026, 1, 13), "virtual_ride", 0.0, 3600.0),
        ]
    )
    trimp = _trimp_rows(
        [
            (1, date(2026, 1, 5), 90.0),
            (2, date(2026, 1, 6), 60.0),
            (3, date(2026, 1, 13), 70.0),
        ]
    )
    grp = metrics.weekly_group_summary(acts, trimp)
    tot = metrics.weekly_summary(acts, trimp)
    summed = grp.groupby("week_end")["trimp"].sum()
    assert summed.tolist() == pytest.approx(tot["trimp"].tolist())


def test_weekly_group_summary_empty():
    assert metrics.weekly_group_summary(pd.DataFrame(), pd.DataFrame()).empty


def test_group_ctl_shared_index_and_decay():
    acts = _acts_sport(
        [
            (1, date(2026, 1, 1), "running", 10_000.0, 3600.0),
            (2, date(2026, 1, 1), "cycling", 0.0, 3600.0),
            (3, date(2026, 1, 10), "cycling", 0.0, 3600.0),
        ]
    )
    trimp = _trimp_rows(
        [
            (1, date(2026, 1, 1), 100.0),
            (2, date(2026, 1, 1), 50.0),
            (3, date(2026, 1, 10), 50.0),
        ]
    )
    out = metrics.group_ctl(acts, trimp)
    assert list(out.columns) == ["run", "cycle"]  # GROUP_ORDER, absent groups omitted
    assert len(out) == 10  # global continuous range, both groups
    # run had load only on day 1: CTL must decay over the rest-day tail
    assert out["run"].iloc[-1] < out["run"].iloc[0]


def test_group_ctl_as_of_extends_rest_day_decay():
    acts = _acts_sport([(1, date(2026, 1, 1), "running", 10_000.0, 3600.0)])
    trimp = _trimp_rows([(1, date(2026, 1, 1), 100.0)])
    out = metrics.group_ctl(acts, trimp, as_of=date(2026, 1, 8))
    assert out.index[-1] == pd.Timestamp("2026-01-08")
    assert len(out) == 8
    assert out["run"].iloc[-1] < out["run"].iloc[0]


def test_group_ctl_empty():
    assert metrics.group_ctl(pd.DataFrame(), pd.DataFrame()).empty
