"""Plan adherence — prescribed (plan) vs actual (logged) load by week (pure)."""
from __future__ import annotations

from datetime import date

import pandas as pd

from opentrainer.analysis.planning import load as pl

_COLS = ["week_start", "prescribed_load", "actual_load", "ratio"]


def weekly_adherence(plan_workouts, activities, trimp_rows, today: date) -> pd.DataFrame:
    if not plan_workouts:
        return pd.DataFrame(columns=_COLS)
    pw = pd.DataFrame(plan_workouts)
    pw["d"] = pd.to_datetime(pw["date"])
    pw = pw[pw["d"].dt.date <= today]
    if pw.empty:
        return pd.DataFrame(columns=_COLS)
    pw["week"] = pw["d"].dt.to_period("W").dt.start_time
    presc = pw.groupby("week")["target_load"].sum()

    nd = pl.normalized_daily_load(activities, trimp_rows)
    if nd.empty:
        act = pd.Series(dtype="float64")
    else:
        nd = nd.copy()
        nd["week"] = pd.to_datetime(nd["date"]).dt.to_period("W").dt.start_time
        act = nd.groupby("week")["load"].sum()

    out = pd.DataFrame({"prescribed_load": presc})
    out["actual_load"] = act.reindex(out.index).fillna(0.0)
    out["ratio"] = out["actual_load"] / out["prescribed_load"].where(out["prescribed_load"] > 0)
    out = out.reset_index().rename(columns={"week": "week_start"})
    return out[_COLS]


def overall_adherence(weekly_df: pd.DataFrame) -> float:
    if weekly_df.empty or weekly_df["prescribed_load"].sum() <= 0:
        return 0.0
    return float(weekly_df["actual_load"].sum() / weekly_df["prescribed_load"].sum())
