from __future__ import annotations

from datetime import date

import pandas as pd

from opentrainer.analysis.planning import record


def test_compute_record_matches_loads():
    pw = [{"id": 7, "date": "2026-01-05", "target_load": 50.0}]
    nd = pd.DataFrame({"date": [date(2026, 1, 5)], "load": [40.0]})
    row = record.compute_record(pw, nd, "green", date(2026, 1, 5))
    assert row["plan_workout_id"] == 7
    assert row["prescribed_load"] == 50.0
    assert row["actual_load"] == 40.0
    assert row["match_score"] == 0.8
    assert row["readiness_band"] == "green"


def test_compute_record_no_workout():
    row = record.compute_record([], pd.DataFrame(), "amber", date(2026, 1, 5))
    assert row["plan_workout_id"] is None
    assert row["prescribed_load"] == 0.0
    assert row["match_score"] is None
    assert row["readiness_band"] == "amber"
