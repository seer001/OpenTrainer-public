"""Tests for the weekly-report metric cluster (weekly_summary, vo2max_direction, sleep_debt)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from opentrainer.analysis import metrics


def _acts(rows):
    """rows: list of (local_date, distance_m, duration_s)."""
    return pd.DataFrame(
        {
            "local_date": [r[0] for r in rows],
            "distance_m": [r[1] for r in rows],
            "duration_s": [r[2] for r in rows],
        }
    )


def _trimp(rows):
    """rows: list of (local_date, trimp)."""
    return pd.DataFrame(
        {
            "local_date": [r[0] for r in rows],
            "activity_id": list(range(1, len(rows) + 1)),
            "trimp": [r[1] for r in rows],
        }
    )


# ------------------------------------------------------------- weekly_summary
def test_weekly_summary_empty():
    out = metrics.weekly_summary(pd.DataFrame(), pd.DataFrame())
    assert out.empty


def test_weekly_summary_totals_and_ramp():
    # Mondays of three ISO weeks: 2026-01-05, -12, -19
    acts = _acts(
        [
            (date(2026, 1, 5), 10_000, 3600),
            (date(2026, 1, 12), 12_000, 4000),
            (date(2026, 1, 19), 14_000, 4400),
        ]
    )
    trimp = _trimp(
        [
            (date(2026, 1, 5), 100.0),
            (date(2026, 1, 12), 120.0),
            (date(2026, 1, 19), 150.0),
        ]
    )
    out = metrics.weekly_summary(acts, trimp)
    assert len(out) == 3
    assert out["distance_km"].tolist() == [10.0, 12.0, 14.0]
    assert np.isnan(out["ramp_pct"].iloc[0])  # no previous week
    assert out["ramp_pct"].iloc[1] == 20.0
    assert out["ramp_pct"].iloc[2] == 25.0


def test_weekly_summary_flags_sustained_ramp():
    acts = _acts(
        [
            (date(2026, 1, 5), 10_000, 3600),
            (date(2026, 1, 12), 12_000, 4000),
            (date(2026, 1, 19), 14_000, 4400),
        ]
    )
    trimp = _trimp(
        [
            (date(2026, 1, 5), 100.0),
            (date(2026, 1, 12), 120.0),  # +20% (week 1 above threshold)
            (date(2026, 1, 19), 150.0),  # +25% (week 2 above) -> flag
        ]
    )
    out = metrics.weekly_summary(acts, trimp)
    assert out["ramp_flag"].tolist() == [False, False, True]


def test_weekly_summary_single_spike_not_flagged():
    acts = _acts(
        [
            (date(2026, 1, 5), 10_000, 3600),
            (date(2026, 1, 12), 12_000, 4000),
            (date(2026, 1, 19), 10_000, 3600),
        ]
    )
    trimp = _trimp(
        [
            (date(2026, 1, 5), 100.0),
            (date(2026, 1, 12), 150.0),  # +50%, single week only
            (date(2026, 1, 19), 100.0),
        ]
    )
    out = metrics.weekly_summary(acts, trimp)
    assert not out["ramp_flag"].any()


def test_weekly_summary_as_of_ends_on_current_week_with_zero_activity():
    acts = _acts([(date(2026, 1, 19), 14_000, 4400)])
    trimp = _trimp([(date(2026, 1, 19), 150.0)])
    out = metrics.weekly_summary(acts, trimp, as_of=date(2026, 2, 4))
    assert out.index[-1] == pd.Timestamp("2026-02-08")
    assert out.iloc[-1]["distance_km"] == 0.0
    assert out.iloc[-1]["trimp"] == 0.0


# ---------------------------------------------------------- vo2max_direction
def _trend(values, start="2026-01-01"):
    idx = pd.date_range(start, periods=len(values), freq="D")
    return pd.Series(values, index=idx, dtype="float64")


def test_vo2max_direction_up():
    assert metrics.vo2max_direction(_trend([50.0] * 10 + [51.5] * 10)) == "up"


def test_vo2max_direction_down():
    assert metrics.vo2max_direction(_trend([51.5] * 10 + [50.0] * 10)) == "down"


def test_vo2max_direction_deadband_absorbs_quantization():
    # one staircase step of 0.4 stays inside the 0.5 deadband
    assert metrics.vo2max_direction(_trend([50.0] * 10 + [50.4] * 10)) == "flat"


def test_vo2max_direction_empty_is_flat():
    assert metrics.vo2max_direction(pd.Series(dtype="float64")) == "flat"


def test_vo2max_direction_only_looks_at_window():
    # big rise long ago, flat in the last 42 days
    vals = [40.0] * 5 + [50.0] * 60
    assert metrics.vo2max_direction(_trend(vals), window_days=42) == "flat"


# ----------------------------------------------------------------- sleep_debt
def _wellness(rows):
    """rows: list of (date, sleep_duration_s)."""
    return pd.DataFrame(
        {"date": [r[0] for r in rows], "sleep_duration_s": [r[1] for r in rows]}
    )


def test_sleep_debt_empty():
    assert metrics.sleep_debt(pd.DataFrame()).empty


def test_sleep_debt_explicit_need():
    w = _wellness(
        [
            (date(2026, 6, 1), 7 * 3600),
            (date(2026, 6, 2), 9 * 3600),
            (date(2026, 6, 3), 6 * 3600),
        ]
    )
    out = metrics.sleep_debt(w, need_s=8 * 3600)
    assert out["deficit_h"].tolist() == [1.0, -1.0, 2.0]
    assert out["debt_h"].iloc[-1] == 2.0  # 1 - 1 + 2 within the window


def test_sleep_debt_need_clamped():
    # athlete sleeping 5h median: need clamps up to 6.5h, not 5h
    w = _wellness([(date(2026, 6, 1 + i), 5 * 3600) for i in range(5)])
    out = metrics.sleep_debt(w)
    assert out["need_h"].iloc[0] == 6.5


def test_sleep_debt_missing_nights_are_not_debt():
    w = _wellness(
        [
            (date(2026, 6, 1), 8 * 3600),
            (date(2026, 6, 5), 8 * 3600),  # 3 unknown nights between
        ]
    )
    out = metrics.sleep_debt(w, need_s=8 * 3600)
    assert out["debt_h"].iloc[-1] == 0.0
    assert np.isnan(out["sleep_h"].iloc[1])  # gap kept visible, not zero-filled
