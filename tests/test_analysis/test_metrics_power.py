"""Unit tests for the cycling power / FTP metric core (no IO)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from opentrainer.analysis import metrics


# --------------------------------------------------------------- mean_max_power
def test_mean_max_power_picks_best_window():
    # ramp 0..99: best 10-sample window is the last ten (90..99) → mean 94.5;
    # the full 100-sample window is the whole-ride mean 49.5.
    power = list(range(100))
    mmp = metrics.mean_max_power(power, (10, 100))
    assert mmp[10] == pytest.approx(94.5)
    assert mmp[100] == pytest.approx(49.5)


def test_mean_max_power_omits_windows_longer_than_ride():
    mmp = metrics.mean_max_power([100.0] * 50, (10, 60, 1200))
    assert mmp[10] == pytest.approx(100.0)
    assert 60 not in mmp  # ride shorter than the window
    assert 1200 not in mmp


def test_mean_max_power_treats_gaps_as_zero():
    # a NaN gap must not inflate the average — the best 2-window avoids the gap
    mmp = metrics.mean_max_power([200.0, np.nan, 200.0, 200.0], (2,))
    assert mmp[2] == pytest.approx(200.0)  # samples 3..4, not the gap


# -------------------------------------------------------------- normalized_power
def test_normalized_power_constant_equals_mean():
    # steady power → 30 s rolling mean is flat → NP == that power
    assert metrics.normalized_power([200.0] * 90) == pytest.approx(200.0, abs=1e-6)


def test_normalized_power_exceeds_mean_when_variable():
    # variable power: NP weights the surges (4th power) so NP > arithmetic mean
    power = ([100.0] * 60) + ([300.0] * 60)
    np_val = metrics.normalized_power(power)
    assert np_val > np.mean(power)  # > 200


def test_normalized_power_none_when_too_short():
    assert metrics.normalized_power([200.0] * 10) is None  # < 30 s


# ----------------------------------------------------------------- ftp_from_ride
def test_ftp_from_ride_steady_20min_uses_coggan():
    # near-steady effort: 20-min power is 0.9× the 5-min → quality ok, ×0.95
    mmp = {180: 230.0, 300: 220.0, 720: 205.0, 1200: 200.0}
    ftp, quality, note = metrics.ftp_from_ride(mmp, ride_seconds=2400)
    assert ftp == pytest.approx(190.0)  # 200 × 0.95
    assert quality == "ok"
    assert note == "20min_x0.95"


def test_ftp_from_ride_spiky_falls_back_to_cp_model():
    # 20-min power below 5-min (ratio < 0.85) → not a maximal TT → CP model.
    # Points lie exactly on work = W' + CP·t with W'=9000, CP=150:
    #   t=180 → 200 W, t=300 → 180 W, t=720 → 162.5 W  (slope of P·t vs t = CP = 150)
    mmp = {180: 200.0, 300: 180.0, 720: 162.5, 1200: 150.0}
    ftp, quality, note = metrics.ftp_from_ride(mmp, ride_seconds=2400)
    assert quality == "low"
    assert note == "cp_model"
    assert ftp == pytest.approx(150.0, abs=0.5)


def test_ftp_from_ride_insufficient_when_no_usable_efforts():
    ftp, quality, note = metrics.ftp_from_ride({60: 300.0}, ride_seconds=120)
    assert ftp is None
    assert quality == "insufficient"


# --------------------------------------------------------------- cycling_ftp_trend
def test_cycling_ftp_trend_rolling_max_within_window():
    # two rides 10 days apart, both inside a 42-day window → trend holds the max
    df = pd.DataFrame({"date": ["2026-01-01", "2026-01-11"], "lt_power_w": [180.0, 170.0]})
    s = metrics.cycling_ftp_trend(df, window_days=42)
    assert s.loc["2026-01-01"] == pytest.approx(180.0)
    assert s.loc["2026-01-11"] == pytest.approx(180.0)  # 170 < 180, max retained


def test_cycling_ftp_trend_drops_old_value_outside_window():
    # 50 days apart, 42-day window → the old 180 has aged out by the 2nd ride
    df = pd.DataFrame({"date": ["2026-01-01", "2026-02-20"], "lt_power_w": [180.0, 170.0]})
    s = metrics.cycling_ftp_trend(df, window_days=42)
    assert s.loc["2026-02-20"] == pytest.approx(170.0)


def test_cycling_ftp_trend_empty():
    s = metrics.cycling_ftp_trend(pd.DataFrame(columns=["date", "lt_power_w"]))
    assert s.empty


# ------------------------------------------------------------------- ftp_at_lthr
def _linear_hr_power(slope, intercept, lo=120, hi=185, per_hr=30):
    """Per-second samples with power exactly = slope·hr + intercept across an HR sweep."""
    rows = []
    for hr in range(lo, hi + 1):
        rows += [{"hr": hr, "power_w": slope * hr + intercept}] * per_hr
    return pd.DataFrame(rows)


def test_ftp_at_lthr_reads_power_at_threshold_hr():
    # power = 2·hr + 10 exactly → FTP at LTHR 170 is 2·170+10 = 350
    samples = _linear_hr_power(2.0, 10.0)
    ftp, n, quality = metrics.ftp_at_lthr(samples, lthr=170)
    assert ftp == pytest.approx(350.0, abs=2.0)
    assert quality == "ok"  # LTHR sits inside the fitted HR band → interpolation
    assert n > 500  # samples in the near-threshold band


def test_ftp_at_lthr_insufficient_when_too_few_samples():
    samples = pd.DataFrame({"hr": [160, 165, 170], "power_w": [200, 210, 220]})
    ftp, _n, quality = metrics.ftp_at_lthr(samples, lthr=170)
    assert ftp is None
    assert quality == "insufficient"


def test_ftp_at_lthr_ignores_zero_and_nan():
    samples = _linear_hr_power(2.0, 10.0)
    junk = pd.DataFrame({"hr": [0, 170, np.nan], "power_w": [500, 0, 500]})
    ftp, _n, quality = metrics.ftp_at_lthr(pd.concat([samples, junk]), lthr=170)
    assert ftp == pytest.approx(350.0, abs=2.0)  # garbage rows dropped, fit unchanged
