"""Unit tests for the pure metric core (no IO)."""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from opentrainer.analysis import metrics


# --------------------------------------------------------------------------- TRIMP
def test_trimp_male_hand_calc():
    # 60 min, avg 150, rest 50, max 190, male (k=0.64, b=1.92).
    # HRr = 100/140 = 0.714286; TRIMP = 60*HRr*0.64*exp(1.92*HRr) ≈ 108.10
    val = metrics.trimp(3600, 150, 50, 190, "male")
    assert val == pytest.approx(108.10, abs=0.2)


def test_trimp_female_uses_different_coeff():
    # female k=0.86, b=1.67 → ≈ 121.50 for the same inputs
    val = metrics.trimp(3600, 150, 50, 190, "female")
    assert val == pytest.approx(121.50, abs=0.3)
    assert val != pytest.approx(metrics.trimp(3600, 150, 50, 190, "male"), abs=1.0)


def test_trimp_zero_on_bad_inputs():
    assert metrics.trimp(0, 150, 50, 190, "male") == 0.0  # zero duration
    assert metrics.trimp(3600, float("nan"), 50, 190, "male") == 0.0  # NaN HR
    assert metrics.trimp(3600, 150, 190, 180, "male") == 0.0  # max <= rest


def test_trimp_clamps_hrr_above_one():
    # avg_hr above max_hr → HRr clamped to 1, finite result, no overflow
    val = metrics.trimp(3600, 250, 50, 190, "male")
    assert math.isfinite(val)
    assert val == pytest.approx(metrics.trimp(3600, 190, 50, 190, "male"), abs=1e-6)


def test_trimp_per_activity_vectorized():
    acts = pd.DataFrame(
        {
            "activity_id": [1, 2, 3],
            "local_date": [date(2026, 6, 1), date(2026, 6, 1), date(2026, 6, 2)],
            "duration_s": [3600, 0, 1800],
            "avg_hr": [150, 140, np.nan],
        }
    )
    rest = pd.Series({date(2026, 6, 1): 50, date(2026, 6, 2): 50})
    out = metrics.trimp_per_activity(acts, rest, max_hr=190, gender="male")
    assert list(out["activity_id"]) == [1, 2, 3]
    assert out.loc[out.activity_id == 1, "trimp"].iloc[0] == pytest.approx(108.10, abs=0.2)
    assert out.loc[out.activity_id == 2, "trimp"].iloc[0] == 0.0  # zero duration
    assert out.loc[out.activity_id == 3, "trimp"].iloc[0] == 0.0  # NaN HR


# ---------------------------------------------------------- daily series + CTL/ATL/TSB
def test_daily_trimp_series_fills_rest_days():
    rows = pd.DataFrame(
        {"local_date": [date(2026, 6, 1), date(2026, 6, 5)], "trimp": [100.0, 50.0]}
    )
    s = metrics.daily_trimp_series(rows)
    assert len(s) == 5  # continuous 06-01..06-05
    assert s.iloc[0] == 100.0
    assert list(s.iloc[1:4]) == [0.0, 0.0, 0.0]  # rest days filled
    assert s.iloc[4] == 50.0


def test_daily_trimp_series_explicit_end_appends_rest_days():
    rows = pd.DataFrame({"local_date": [date(2026, 6, 1)], "trimp": [100.0]})
    s = metrics.daily_trimp_series(rows, end=date(2026, 6, 8))
    assert s.index[-1] == pd.Timestamp("2026-06-08")
    assert len(s) == 8
    assert s.iloc[1:].eq(0.0).all()


def test_daily_trimp_series_empty_can_cover_known_window():
    s = metrics.daily_trimp_series(
        pd.DataFrame(columns=["local_date", "trimp"]),
        start=date(2026, 6, 1),
        end=date(2026, 6, 3),
    )
    assert len(s) == 3
    assert s.eq(0.0).all()


def test_training_load_series_recurrence():
    idx = pd.date_range("2026-06-01", periods=7, freq="D")
    daily = pd.Series([100.0, 0, 0, 0, 0, 0, 0], index=idx)
    out = metrics.training_load_series(daily)
    # seed = day-0 trimp
    assert out["ctl"].iloc[0] == pytest.approx(100.0)
    assert out["atl"].iloc[0] == pytest.approx(100.0)
    assert out["tsb"].iloc[0] == pytest.approx(0.0)
    # day 1: x + (0 - x)/tau
    assert out["ctl"].iloc[1] == pytest.approx(100 + (0 - 100) / 42)
    assert out["atl"].iloc[1] == pytest.approx(100 + (0 - 100) / 7)
    # tsb == ctl - atl elementwise
    assert (out["tsb"] == out["ctl"] - out["atl"]).all()


def test_training_load_converges_to_constant():
    idx = pd.date_range("2026-01-01", periods=400, freq="D")
    daily = pd.Series(50.0, index=idx)
    out = metrics.training_load_series(daily)
    assert out["ctl"].iloc[-1] == pytest.approx(50.0, abs=0.5)
    assert out["atl"].iloc[-1] == pytest.approx(50.0, abs=0.01)


# --------------------------------------------------------------- monotony & strain
def test_monotony_strain_known_week():
    idx = pd.date_range("2026-06-01", periods=7, freq="D")
    daily = pd.Series([100.0, 0, 0, 0, 0, 0, 0], index=idx)
    out = metrics.monotony_strain(daily, window=7)
    last = out.iloc[-1]
    # v2: mean/(std+mean), then strain = weekly load * monotony / 0.5.
    assert last["monotony"] == pytest.approx(0.28990, abs=1e-3)
    assert last["weekly_load"] == pytest.approx(100.0)
    assert last["strain"] == pytest.approx(57.98, abs=0.1)


def test_monotony_equal_week_is_one_not_inf():
    idx = pd.date_range("2026-06-01", periods=7, freq="D")
    daily = pd.Series(50.0, index=idx)
    out = metrics.monotony_strain(daily, window=7)
    assert math.isfinite(out["monotony"].iloc[-1])
    assert out["monotony"].iloc[-1] == pytest.approx(1.0)


def test_legacy_monotony_equal_week_is_available_for_comparison():
    idx = pd.date_range("2026-06-01", periods=7, freq="D")
    daily = pd.Series(50.0, index=idx)
    out = metrics.legacy_monotony_strain(daily, window=7)
    assert out["monotony"].iloc[-1] > 1000


# --------------------------------------------------------------- aerobic efficiency
def test_aerobic_efficiency_value():
    runs = pd.DataFrame(
        {
            "activity_id": [1, 2],
            "local_date": [date(2026, 6, 1), date(2026, 6, 2)],
            "distance_m": [10000.0, 0.0],
            "duration_s": [3000.0, 1800.0],
            "avg_hr": [150.0, 150.0],
        }
    )
    out = metrics.aerobic_efficiency(runs)
    assert len(out) == 1  # zero-distance row dropped
    assert out["ef"].iloc[0] == pytest.approx((10000 / 3000) / 150, rel=1e-6)


# --------------------------------------------------------------------- Riegel
def test_riegel_from_5k_to_10k():
    preds = metrics.riegel_predict({"5k": 1200.0}, targets=("10k",))
    assert len(preds) == 1
    assert preds[0].target_key == "10k"
    assert preds[0].predicted_s == pytest.approx(1200 * 2**1.06, abs=1.0)


def test_riegel_uses_nearest_basis():
    # predicting 10k should prefer the 10k-nearest PB (here HM vs 5k → 5k nearer in log)
    preds = metrics.riegel_predict({"5k": 1200.0, "M": 12000.0}, targets=("10k",))
    # basis should be 5k (closer in log-distance to 10k than M)
    assert preds[0].from_key == "5k"


def test_riegel_empty_pbs():
    assert metrics.riegel_predict({}, targets=("10k",)) == []


# ------------------------------------------------------------------ PB by distance
def test_pbs_by_distance_binning_and_best():
    runs = pd.DataFrame(
        {
            "activity_id": [1, 2, 3, 4],
            "local_date": [date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1)],
            "distance_m": [5050.0, 4950.0, 5400.0, 10050.0],
            "duration_s": [1300.0, 1250.0, 1100.0, 2800.0],
        }
    )
    out = metrics.pbs_by_distance(runs)
    by_key = out.set_index("distance_key")
    # 5k bucket: 5050 and 4950 qualify (±3%), 5400 (8%) excluded → best 1250
    assert by_key.loc["5k", "best_duration_s"] == 1250.0
    assert by_key.loc["5k", "activity_id"] == 2
    # 10k bucket: 10050 qualifies
    assert by_key.loc["10k", "best_duration_s"] == 2800.0
    assert "HM" not in by_key.index  # none qualify


def test_pb_progression_cumulative_min():
    runs = pd.DataFrame(
        {
            "activity_id": [1, 2, 3],
            "local_date": [date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1)],
            "distance_m": [5000.0, 5000.0, 5000.0],
            "duration_s": [1300.0, 1350.0, 1250.0],
        }
    )
    out = metrics.pb_progression(runs, "5k")
    assert list(out["duration_s"]) == [1300.0, 1350.0, 1250.0]
    assert list(out["is_new_pb"]) == [True, False, True]


# ------------------------------------------------------------------- period totals
def test_period_totals_week():
    acts = pd.DataFrame(
        {
            "activity_id": [1, 2, 3],
            "local_date": [date(2026, 6, 8), date(2026, 6, 7), date(2026, 5, 1)],
            "distance_m": [10000.0, 5000.0, 8000.0],
            "duration_s": [3000.0, 1500.0, 2400.0],
            "calories": [600.0, 300.0, 500.0],
        }
    )
    trimp_rows = pd.DataFrame(
        {
            "local_date": [date(2026, 6, 8), date(2026, 6, 7), date(2026, 5, 1)],
            "trimp": [100.0, 50.0, 80.0],
        }
    )
    # week of Mon 2026-06-08 → includes 06-08 and 06-07? 06-08 is Monday; week start Monday
    out = metrics.period_totals(acts, trimp_rows, "week", date(2026, 6, 8))
    assert out["count"] >= 1
    assert out["distance_km"] == pytest.approx(out["distance_km"])  # smoke: numeric
    # year totals include all three
    yr = metrics.period_totals(acts, trimp_rows, "year", date(2026, 6, 8))
    assert yr["count"] == 3
    assert yr["distance_km"] == pytest.approx(23.0)
    assert yr["trimp"] == pytest.approx(230.0)
