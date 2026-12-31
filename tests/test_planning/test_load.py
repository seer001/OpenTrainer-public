from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from opentrainer.analysis.planning import load as pl


def _acts(rows):
    # rows: (activity_id, local_date, sport, tss)
    return pd.DataFrame(
        {
            "activity_id": [r[0] for r in rows],
            "local_date": [r[1] for r in rows],
            "sport": [r[2] for r in rows],
            "tss": [r[3] for r in rows],
        }
    )


def _trimp(rows):
    # rows: (activity_id, local_date, trimp)
    return pd.DataFrame(
        {
            "activity_id": [r[0] for r in rows],
            "local_date": [r[1] for r in rows],
            "trimp": [r[2] for r in rows],
        }
    )


def test_method_selection_tss_vs_trimp():
    acts = _acts([
        (1, date(2026, 1, 1), "indoor_cycling", 90.0),  # has TSS → tss
        (2, date(2026, 1, 1), "running", np.nan),       # no TSS → trimp_scaled
    ])
    trimp = _trimp([(1, date(2026, 1, 1), 70.0), (2, date(2026, 1, 1), 100.0)])
    nd = pl.normalized_daily_load(acts, trimp)
    by_act = nd.set_index("activity_id")
    assert by_act.loc[1, "method"] == "tss"
    assert by_act.loc[1, "load"] == 90.0
    assert by_act.loc[2, "method"] == "trimp_scaled"
    assert by_act.loc[2, "load"] == 100.0  # TRIMP_TO_TSS_SCALE default 1.0
    assert set(by_act["sport_group"]) == {"cycle", "run"}


def test_blended_series_has_ctl_atl_tsb():
    acts = _acts([(1, date(2026, 1, 1), "running", np.nan)])
    trimp = _trimp([(1, date(2026, 1, 1), 100.0)])
    nd = pl.normalized_daily_load(acts, trimp)
    s = pl.blended_load_series(nd)
    assert list(s.columns) == ["load", "ctl", "atl", "tsb"]
    assert s["ctl"].iloc[0] == 100.0  # seed = first day load
    assert len(s) == 1


def test_blended_series_as_of_appends_rest_days_and_decays():
    acts = _acts([(1, date(2026, 1, 1), "running", np.nan)])
    trimp = _trimp([(1, date(2026, 1, 1), 100.0)])
    nd = pl.normalized_daily_load(acts, trimp)
    s = pl.blended_load_series(nd, as_of=date(2026, 1, 8))
    assert s.index[-1] == pd.Timestamp("2026-01-08")
    assert s["load"].iloc[1:].eq(0.0).all()
    assert s["ctl"].iloc[-1] < s["ctl"].iloc[0]
    assert s["atl"].iloc[-1] < s["atl"].iloc[0]


def test_ramp_guardrail_flags_spike():
    idx = pd.date_range("2026-01-01", periods=14, freq="D")
    ctl = pd.Series([50.0] * 7 + [200.0] * 7, index=idx)
    out = pl.ramp_guardrail(ctl, cap_pct=1.5)
    assert out["over_ramp"].iloc[-1]  # last day exceeds 1.5% w/w cap


def test_tsb_floor_breached():
    idx = pd.date_range("2026-01-01", periods=3, freq="D")
    tsb = pd.Series([-10.0, -35.0, -5.0], index=idx)
    out = pl.tsb_floor_breached(tsb, floor=-30.0)
    assert out.tolist() == [False, True, False]


def test_multisport_no_nan_contamination():
    acts = _acts([
        (1, date(2026, 1, 1), "running", np.nan),
        (2, date(2026, 1, 2), "indoor_cycling", 80.0),
        (3, date(2026, 1, 3), "hiking", np.nan),
    ])
    trimp = _trimp([
        (1, date(2026, 1, 1), 100.0),
        (2, date(2026, 1, 2), 60.0),
        (3, date(2026, 1, 3), 40.0),
    ])
    nd = pl.normalized_daily_load(acts, trimp)
    s = pl.blended_load_series(nd)
    assert not s[["load", "ctl", "atl", "tsb"]].isna().any().any()
    assert s["load"].sum() > 0


def test_ctl_rises_and_tsb_drops_under_sustained_ramp():
    # 10 easy days (20) then 30 hard days (100): CTL must climb above its seed,
    # and the faster ATL must outrun CTL so TSB goes negative during the ramp.
    loads = [20.0] * 10 + [100.0] * 30
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(len(loads))]
    acts = _acts([(i, days[i], "running", np.nan) for i in range(len(loads))])
    trimp = _trimp([(i, days[i], loads[i]) for i in range(len(loads))])
    s = pl.blended_load_series(pl.normalized_daily_load(acts, trimp))
    assert s["ctl"].iloc[-1] > s["ctl"].iloc[0]   # chronic load accumulated
    assert s["tsb"].iloc[-1] < 0                    # acute outran chronic (fatigued)
