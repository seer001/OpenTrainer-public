from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from opentrainer.analysis.planning import state


def _wellness(n=40):
    d = [date(2026, 1, 1) + timedelta(days=i) for i in range(n)]
    return pd.DataFrame({"date": d, "resting_hr": [45] * n, "sleep_score": [85] * n,
                         "body_battery_high": [90] * n, "sleep_duration_s": [27000] * n})


def _hrv(n=40):
    d = [date(2026, 1, 1) + timedelta(days=i) for i in range(n)]
    return pd.DataFrame({"date": d, "last_night_avg_ms": [70.0] * n, "weekly_avg_ms": [70.0] * n})


def _load():
    idx = pd.date_range("2026-01-01", periods=40, freq="D")
    return pd.DataFrame({"load": [60.0] * 40, "ctl": [55.0] * 40, "atl": [50.0] * 40,
                         "tsb": [5.0] * 40}, index=idx)


def test_build_state_returns_valid():
    s = state.build_state(date(2026, 2, 9), _wellness(), _hrv(), _load(),
                          weekly_adherence_df=pd.DataFrame(), planned_week_load=45.0)
    assert s.readiness_band in ("green", "amber", "red")
    assert s.ctl == 55.0 and s.tsb == 5.0
    # ctl_vs_plan is now a load ratio (actual_week/planned_week - 1); no adherence df → 0.0
    assert s.ctl_vs_plan == 0.0
    assert s.adherence_7d == 1.0


def test_adherence_wired_from_last_week():
    adf = pd.DataFrame({"week_start": [date(2026, 2, 2)], "prescribed_load": [100.0],
                        "actual_load": [60.0], "ratio": [0.6]})
    s = state.build_state(date(2026, 2, 9), _wellness(), _hrv(), _load(),
                          weekly_adherence_df=adf, planned_week_load=50.0)
    assert s.adherence_7d == 0.6


def test_sparse_hrv_trend_is_zero():
    short = _hrv(3)
    s = state.build_state(date(2026, 1, 3), _wellness(3), short, _load(),
                          weekly_adherence_df=pd.DataFrame(), planned_week_load=0.0)
    assert s.hrv_trend == 0.0


def test_ctl_vs_plan_is_load_ratio():
    adf = pd.DataFrame({"week_start": [date(2026, 2, 2)], "prescribed_load": [100.0],
                        "actual_load": [120.0], "ratio": [1.2]})
    s = state.build_state(date(2026, 2, 9), _wellness(), _hrv(), _load(),
                          weekly_adherence_df=adf, planned_week_load=100.0)
    assert abs(s.ctl_vs_plan - 0.2) < 1e-9   # 120/100 - 1


def test_build_state_does_not_read_future_load_row():
    load = pd.DataFrame(
        {
            "load": [10.0, 99.0], "ctl": [11.0, 99.0],
            "atl": [12.0, 99.0], "tsb": [-1.0, 0.0],
        },
        index=pd.to_datetime(["2026-01-01", "2026-01-03"]),
    )
    s = state.build_state(
        date(2026, 1, 2), _wellness(2), _hrv(2), load,
        weekly_adherence_df=pd.DataFrame(), planned_week_load=0.0,
    )
    assert s.ctl == 11.0
    assert s.atl == 12.0
