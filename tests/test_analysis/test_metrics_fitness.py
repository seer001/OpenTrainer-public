"""Tests for fitness & race-prediction metrics (cluster 1)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from opentrainer.analysis import metrics


# ------------------------------------------------------------- Daniels VO2 model
def test_daniels_vo2_hand_calc():
    # v = 222.222 m/min → VO2 = -4.6 + 0.182258v + 0.000104v² ≈ 41.04
    assert metrics.daniels_vo2(222.222) == pytest.approx(41.04, abs=0.1)


def test_effective_vo2max_hand_calc():
    runs = pd.DataFrame(
        {
            "activity_id": [1],
            "local_date": [date(2026, 6, 1)],
            "distance_m": [10000.0],
            "duration_s": [2700.0],   # 45 min → v=222.22 m/min, VO2≈41.04
            "avg_hr": [160.0],
        }
    )
    rest = pd.Series({date(2026, 6, 1): 50.0})
    out = metrics.effective_vo2max(runs, max_hr=190, rest_hr_by_date=rest)
    # HRR=(160-50)/(190-50)=0.7857; VO2max=41.04/0.7857≈52.2
    assert out["vo2max"].iloc[0] == pytest.approx(52.2, abs=0.4)


def test_effective_vo2max_drops_bad_rows():
    runs = pd.DataFrame(
        {
            "activity_id": [1, 2],
            "local_date": [date(2026, 6, 1), date(2026, 6, 2)],
            "distance_m": [10000.0, 0.0],   # zero distance dropped
            "duration_s": [2700.0, 1800.0],
            "avg_hr": [160.0, float("nan")],
        }
    )
    rest = pd.Series({date(2026, 6, 1): 50.0, date(2026, 6, 2): 50.0})
    out = metrics.effective_vo2max(runs, max_hr=190, rest_hr_by_date=rest)
    assert len(out) == 1


def test_vo2max_trend_rolling_max():
    idx = [date(2026, 1, 1) + timedelta(days=i) for i in range(40)]
    per_run = pd.DataFrame({"local_date": idx, "vo2max": [50.0 + (i % 5) for i in range(40)]})
    s = metrics.vo2max_trend(per_run, window_days=30)
    assert s.iloc[-1] == pytest.approx(54.0)  # rolling max within window
    assert metrics.legacy_vo2max_trend(per_run, window_days=30).equals(s)


def test_vo2max_trend_expires_when_as_of_is_outside_window():
    per_run = pd.DataFrame({"local_date": [date(2026, 1, 1)], "vo2max": [52.0]})
    s = metrics.vo2max_trend(per_run, window_days=30, as_of=date(2026, 2, 1))
    assert s.index[-1] == pd.Timestamp("2026-02-01")
    assert pd.isna(s.iloc[-1])


# ------------------------------------------------------------------- VDOT / paces
def test_vdot_from_race_5k():
    # 5 km in 20:00 → VDOT ≈ 49.8 (Daniels table)
    assert metrics.vdot_from_race(5000, 1200) == pytest.approx(49.8, abs=0.6)


def test_daniels_paces_ordering_and_value():
    paces = metrics.daniels_paces(50.0)  # s/km per zone
    # Easy slowest (largest s/km) → Repetition fastest (smallest)
    assert paces["E"] > paces["M"] > paces["T"] > paces["I"] > paces["R"]
    assert paces["T"] == pytest.approx(255, abs=8)  # threshold ≈ 4:15/km at VDOT 50


# ------------------------------------------------------------- race predictions
def test_race_predict_models_have_all_models():
    preds = metrics.race_predict_models({"5k": 1200.0}, targets=("10k",))
    models = {p.model for p in preds}
    assert {"riegel", "vdot", "cameron"} <= models


def test_riegel_within_models():
    preds = metrics.race_predict_models({"5k": 1200.0}, targets=("10k",))
    rie = next(p for p in preds if p.model == "riegel")
    assert rie.predicted_s == pytest.approx(1200 * 2**1.06, abs=2)


def test_cameron_10k_from_5k():
    preds = metrics.race_predict_models({"5k": 1200.0}, targets=("10k",))
    cam = next(p for p in preds if p.model == "cameron")
    assert cam.predicted_s == pytest.approx(2499, abs=20)


def test_vdot_prediction_roundtrips():
    # predicting the same distance from its own VDOT recovers the time
    vdot = metrics.vdot_from_race(5000, 1200)
    preds = metrics.race_predict_models({"5k": 1200.0}, vdot=vdot, targets=("5k",))
    v = next(p for p in preds if p.model == "vdot")
    assert v.predicted_s == pytest.approx(1200, abs=15)


# --------------------------------------------------------- basic endurance / shape
def test_basic_endurance_anchors():
    assert metrics.basic_endurance(10.0) == pytest.approx(17.0, abs=0.5)
    assert metrics.basic_endurance(21.0975) == pytest.approx(42.5, abs=1.0)
    assert metrics.basic_endurance(42.195) == pytest.approx(100.0, abs=1.5)


def test_marathon_shape_monotonic_and_empty():
    today = date(2026, 6, 30)

    def runs_weekly(km_per_run, long_km):
        rows = []
        for i in range(20):  # ~20 weeks of one run/wk
            rows.append({"local_date": today - timedelta(weeks=i), "distance_m": km_per_run * 1000})
        rows.append({"local_date": today - timedelta(days=3), "distance_m": long_km * 1000})
        return pd.DataFrame(rows)

    low = metrics.marathon_shape(runs_weekly(8, 12), today).shape_pct
    high = metrics.marathon_shape(runs_weekly(20, 32), today).shape_pct
    assert high > low
    empty = pd.DataFrame(columns=["local_date", "distance_m"])
    assert metrics.marathon_shape(empty, today).shape_pct == 0.0


def test_marathon_shape_excludes_future_runs():
    today = date(2026, 6, 30)
    runs = pd.DataFrame(
        {
            "local_date": [today - timedelta(days=1), today + timedelta(days=1)],
            "distance_m": [10_000.0, 100_000.0],
        }
    )
    shape = metrics.legacy_marathon_shape(runs, today, weeks=1)
    assert shape.long_run_component == pytest.approx(metrics.basic_endurance(10.0))


# ----------------------------------------------------- GAP-aware effective VO2max
def test_effective_vo2max_uses_gap_when_given():
    runs = pd.DataFrame(
        {
            "activity_id": [1],
            "local_date": [date(2026, 6, 1)],
            "sport": ["trail_running"],
            "distance_m": [8000.0],
            "duration_s": [3600.0],  # raw v=133 m/min — slow trail pace
            "avg_hr": [160.0],
            "grade_adjusted_pace_s_per_km": [270.0],  # GAP 4:30/km → v=222.22
        }
    )
    rest = pd.Series({date(2026, 6, 1): 50.0})
    out = metrics.effective_vo2max(runs, 190, rest, gap_col="grade_adjusted_pace_s_per_km")
    # same velocity as the 10k/45min road hand-calc → same VO2max
    assert out["vo2max"].iloc[0] == pytest.approx(52.2, abs=0.4)


def test_effective_vo2max_drops_trail_without_gap():
    runs = pd.DataFrame(
        {
            "activity_id": [1, 2],
            "local_date": [date(2026, 6, 1), date(2026, 6, 2)],
            "sport": ["trail_running", "running"],
            "distance_m": [8000.0, 10000.0],
            "duration_s": [3600.0, 2700.0],
            "avg_hr": [160.0, 160.0],
            "grade_adjusted_pace_s_per_km": [None, None],
        }
    )
    rest = pd.Series({date(2026, 6, 1): 50.0, date(2026, 6, 2): 50.0})
    out = metrics.effective_vo2max(runs, 190, rest, gap_col="grade_adjusted_pace_s_per_km")
    assert out["activity_id"].tolist() == [2]  # road run kept on raw pace


def test_effective_vo2max_legacy_without_gap_col():
    runs = pd.DataFrame(
        {
            "activity_id": [1],
            "local_date": [date(2026, 6, 1)],
            "sport": ["trail_running"],
            "distance_m": [10000.0],
            "duration_s": [2700.0],
            "avg_hr": [160.0],
        }
    )
    rest = pd.Series({date(2026, 6, 1): 50.0})
    out = metrics.effective_vo2max(runs, 190, rest)  # no gap_col → trail kept as-is
    assert len(out) == 1
