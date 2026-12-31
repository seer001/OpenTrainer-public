"""Tests for per-activity (stream-based) detail metrics."""

from __future__ import annotations

import pandas as pd
import pytest

from opentrainer.analysis import metrics


def test_aerobic_decoupling_positive_on_hr_drift():
    # Same pace, HR rises in 2nd half → positive decoupling (~9%).
    recs = pd.DataFrame(
        {
            "hr": [150, 150, 165, 165],
            "pace_s_per_km": [300.0, 300.0, 300.0, 300.0],
        }
    )
    dec = metrics.aerobic_decoupling(recs)
    assert dec == pytest.approx(9.09, abs=0.5)


def test_aerobic_decoupling_nan_when_too_short():
    recs = pd.DataFrame({"hr": [150], "pace_s_per_km": [300.0]})
    assert pd.isna(metrics.aerobic_decoupling(recs))


def test_time_in_zones_counts_samples():
    recs = pd.DataFrame({"hr": [130, 130, 150, 170]})
    out = metrics.time_in_zones(recs, bounds=[140, 160, 180])
    z = out.set_index("zone_index")["seconds"]
    assert z.loc[1] == 2  # <140
    assert z.loc[2] == 1  # 140–160
    assert z.loc[3] == 1  # 160–180
