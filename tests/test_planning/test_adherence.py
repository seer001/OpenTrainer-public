from __future__ import annotations

from datetime import date

import pandas as pd

from opentrainer.analysis.planning import adherence


def _pw(rows):
    return [{"date": d, "target_load": x} for d, x in rows]


def _acts(rows):
    return pd.DataFrame({"activity_id": [r[0] for r in rows], "local_date": [r[1] for r in rows],
                         "sport": [r[2] for r in rows], "tss": [r[3] for r in rows]})


def _trimp(rows):
    return pd.DataFrame({"activity_id": [r[0] for r in rows], "local_date": [r[1] for r in rows],
                         "trimp": [r[2] for r in rows]})


def test_weekly_buckets_and_ratio():
    pw = _pw([("2026-01-05", 100.0), ("2026-01-06", 50.0)])
    acts = _acts([(1, date(2026, 1, 5), "running", None), (2, date(2026, 1, 6), "running", None)])
    trimp = _trimp([(1, date(2026, 1, 5), 90.0), (2, date(2026, 1, 6), 30.0)])
    out = adherence.weekly_adherence(pw, acts, trimp, today=date(2026, 1, 31))
    assert len(out) == 1
    row = out.iloc[0]
    assert row["prescribed_load"] == 150.0
    assert row["actual_load"] == 120.0
    assert row["ratio"] == 0.8


def test_future_weeks_excluded():
    pw = _pw([("2026-01-05", 100.0), ("2026-06-01", 100.0)])
    out = adherence.weekly_adherence(pw, pd.DataFrame(), pd.DataFrame(), today=date(2026, 1, 10))
    assert len(out) == 1


def test_empty_plan():
    out = adherence.weekly_adherence([], pd.DataFrame(), pd.DataFrame(), today=date(2026, 1, 10))
    assert out.empty
    assert adherence.overall_adherence(out) == 0.0


def test_overall_is_load_weighted():
    pw = _pw([("2026-01-05", 100.0), ("2026-01-12", 100.0)])
    acts = _acts([(1, date(2026, 1, 5), "running", None), (2, date(2026, 1, 12), "running", None)])
    trimp = _trimp([(1, date(2026, 1, 5), 50.0), (2, date(2026, 1, 12), 150.0)])
    out = adherence.weekly_adherence(pw, acts, trimp, today=date(2026, 1, 31))
    assert adherence.overall_adherence(out) == 1.0
