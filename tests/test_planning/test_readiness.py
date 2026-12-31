from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from opentrainer.analysis.planning import readiness as rd


def _dates(n, start=date(2026, 1, 1)):
    return [start + timedelta(days=i) for i in range(n)]


def _hrv(values, start=date(2026, 1, 1)):
    d = _dates(len(values), start)
    return pd.DataFrame({"date": d, "last_night_avg_ms": values, "weekly_avg_ms": values})


def _well(rhr, sleep, bb, start=date(2026, 1, 1)):
    d = _dates(len(rhr), start)
    return pd.DataFrame(
        {"date": d, "resting_hr": rhr, "sleep_score": sleep, "body_battery_high": bb}
    )


def test_stable_history_is_green():
    n = 40
    hrv = _hrv([70.0] * n)
    well = _well([44] * n, [88] * n, [90] * n)
    load = pd.DataFrame()
    out = rd.readiness(well, hrv, load, day=date(2026, 1, 1) + timedelta(days=n - 1))
    assert out.band == "green"
    assert "hrv" in out.components


def test_sustained_hrv_drop_is_red():
    n = 40
    vals = [70.0] * (n - 3) + [50.0, 49.0, 48.0]  # last 3 days well below baseline
    hrv = _hrv(vals)
    well = _well([44] * n, [88] * n, [90] * n)
    out = rd.readiness(well, hrv, pd.DataFrame(), day=date(2026, 1, 1) + timedelta(days=n - 1))
    assert out.band == "red"
    assert "hrv" in out.drivers


def test_single_bad_night_does_not_flip_band():
    n = 40
    vals = [70.0] * (n - 1) + [50.0]  # one bad night only; 7-day rolling absorbs it
    hrv = _hrv(vals)
    well = _well([44] * n, [88] * n, [90] * n)
    out = rd.readiness(well, hrv, pd.DataFrame(), day=date(2026, 1, 1) + timedelta(days=n - 1))
    assert out.band in {"green", "amber"}
    assert out.band != "red"


def test_secondary_degradation_is_amber():
    n = 40
    hrv = _hrv([70.0] * n)
    rhr = [44] * (n - 1) + [60]            # spiked resting HR today
    sleep = [88] * (n - 1) + [40]          # poor sleep today
    bb = [90] * (n - 1) + [40]             # low body battery today
    well = _well(rhr, sleep, bb)
    out = rd.readiness(well, hrv, pd.DataFrame(), day=date(2026, 1, 1) + timedelta(days=n - 1))
    assert out.band == "amber"


def test_rpe_absent_is_ignored_not_imputed():
    n = 40
    hrv = _hrv([70.0] * n)
    well = _well([44] * n, [88] * n, [90] * n)  # no 'rpe' column
    out = rd.readiness(well, hrv, pd.DataFrame(), day=date(2026, 1, 1) + timedelta(days=n - 1))
    assert "rpe" not in out.components


def test_no_current_recovery_data_is_unknown():
    out = rd.readiness(pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), day=date(2026, 1, 1))
    assert out.band == "unknown"
    assert out.score is None
    assert out.drivers == ["insufficient_current_data"]


def test_stale_recovery_history_is_unknown_not_green():
    n = 40
    hrv = _hrv([70.0] * n)
    well = _well([44] * n, [88] * n, [90] * n)
    stale_day = date(2026, 1, 1) + timedelta(days=n + 4)
    out = rd.readiness(well, hrv, pd.DataFrame(), day=stale_day)
    assert out.band == "unknown"
    assert out.score is None
