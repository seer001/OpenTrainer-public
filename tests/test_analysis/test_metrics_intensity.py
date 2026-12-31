"""Tests for zone-based intensity metrics (zone_time_weekly, intensity_split)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from opentrainer.analysis import metrics


def _zones(rows):
    """rows: list of (activity_id, sport, duration_s, local_date, zone_index, time_s)."""
    return pd.DataFrame(
        rows,
        columns=["activity_id", "sport", "duration_s", "local_date", "zone_index", "time_s"],
    )


def _acts(rows):
    """rows: list of (local_date, sport, duration_s)."""
    return pd.DataFrame(
        {
            "local_date": [r[0] for r in rows],
            "sport": [r[1] for r in rows],
            "duration_s": [r[2] for r in rows],
        }
    )


def test_zone_time_weekly_empty():
    assert metrics.zone_time_weekly(pd.DataFrame()).empty


def test_zone_time_weekly_sums_per_week_and_zone():
    z = _zones(
        [
            (1, "running", 3600, date(2026, 1, 5), 1, 1800),
            (1, "running", 3600, date(2026, 1, 5), 2, 1800),
            (2, "running", 3600, date(2026, 1, 7), 1, 3600),  # same ISO week
            (3, "running", 3600, date(2026, 1, 12), 3, 3600),  # next week
        ]
    )
    out = metrics.zone_time_weekly(z)
    assert len(out) == 2
    week1 = out.iloc[0]
    assert week1[1] == 1.5  # 1800 + 3600 s
    assert week1[2] == 0.5
    assert out.iloc[1][3] == 1.0


def test_zone_time_weekly_filters_to_run_sports():
    z = _zones(
        [
            (1, "running", 3600, date(2026, 1, 5), 1, 3600),
            (2, "indoor_cycling", 3600, date(2026, 1, 5), 5, 3600),
        ]
    )
    out = metrics.zone_time_weekly(z)
    assert 5 not in out.columns  # cycling zone time excluded
    assert out.iloc[0][1] == 1.0
    # opt-out includes everything
    all_sports = metrics.zone_time_weekly(z, sports=None)
    assert all_sports.iloc[0][5] == 1.0


def test_intensity_split_z3_counts_as_hard():
    z = _zones(
        [
            (1, "running", 3600, date(2026, 1, 5), 1, 2400),
            (1, "running", 3600, date(2026, 1, 5), 2, 600),
            (1, "running", 3600, date(2026, 1, 5), 3, 1000),  # Z3 -> hard side
        ]
    )
    acts = _acts([(date(2026, 1, 5), "running", 4000)])
    out = metrics.intensity_split(z, acts)
    assert out["easy_h"].iloc[0] == pytest.approx(3000 / 3600)
    assert out["hard_h"].iloc[0] == pytest.approx(1000 / 3600)
    assert out["easy_pct"].iloc[0] == pytest.approx(75.0)


def test_intensity_split_coverage():
    # 1h of zone rows against 2h of run time that week -> coverage 0.5
    z = _zones([(1, "running", 3600, date(2026, 1, 5), 1, 3600)])
    acts = _acts(
        [
            (date(2026, 1, 5), "running", 3600),
            (date(2026, 1, 7), "running", 3600),  # same week, no zone rows
        ]
    )
    out = metrics.intensity_split(z, acts)
    assert out["coverage"].iloc[0] == 0.5


def test_intensity_split_empty():
    out = metrics.intensity_split(pd.DataFrame(), pd.DataFrame())
    assert out.empty
    assert list(out.columns) == ["easy_h", "hard_h", "easy_pct", "hard_pct", "coverage"]


def test_intensity_split_zero_week_is_nan_not_zero():
    z = _zones([(1, "running", 3600, date(2026, 1, 5), 1, 0)])
    acts = _acts([(date(2026, 1, 5), "running", 3600)])
    out = metrics.intensity_split(z, acts)
    assert np.isnan(out["easy_pct"].iloc[0])
