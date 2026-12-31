"""Assemble adapt.AthleteState from live wellness/HRV/load/adherence (pure).

Two of these signals exist because of what the evidence says and what the data
can actually deliver. Roete et al. found that power output, submaximal heart
rate, heart-rate recovery, RPE and mood reflect functional overreaching while
HRV does not. Any of those inputs may be absent, so efficiency (speed per
heartbeat, recent versus baseline) is computed only when supported.
`markers_available`
reports what could be produced so the verdict can say what it was missing rather
than implying it weighed everything.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from opentrainer.analysis import metrics
from opentrainer.analysis.planning import adapt, readiness


def _hrv_trend_z(hrv: pd.DataFrame, day: date, window: int = 7) -> float:
    if hrv is None or hrv.empty or "last_night_avg_ms" not in hrv:
        return 0.0
    s = hrv[["date", "last_night_avg_ms"]].dropna()
    if s.empty:
        return 0.0
    s = s.set_index(pd.to_datetime(s["date"]))["last_night_avg_ms"].astype(
        "float64"
    ).sort_index()
    s = s[s.index <= pd.Timestamp(day)]
    if len(s) < window + 1:
        return 0.0
    recent = s.iloc[-window:]
    slope = float(recent.iloc[-1] - recent.iloc[0])
    sd = s.iloc[-28:].std(ddof=0)
    return slope / sd if sd and not pd.isna(sd) else 0.0


def _efficiency_trend(
    activities: pd.DataFrame,
    day: date,
    recent_days: int = 28,
    baseline_days: int = 112,
    min_minutes: float = 20.0,
) -> tuple[float, bool]:
    """z of recent speed-per-heartbeat against a longer baseline.

    Negative means the same pace is costing more heart rate — the field form of
    the submaximal-heart-rate marker. Grade-adjusted pace is required so a hilly
    month does not read as accumulated fatigue.

    Returns (z, computable). When it is not computable the caller must not treat
    zero as "no decline"; that is what the flag is for.
    """
    needed = {"avg_hr", "grade_adjusted_pace_s_per_km", "duration_s"}
    date_col = "local_date" if "local_date" in getattr(activities, "columns", []) else "date"
    if activities is None or activities.empty or not needed <= set(activities.columns):
        return 0.0, False
    frame = activities[[date_col, *needed]].dropna()
    frame = frame[
        (frame["duration_s"] >= min_minutes * 60)
        & (frame["grade_adjusted_pace_s_per_km"] > 0)
        & (frame["avg_hr"] > 0)
    ]
    if frame.empty:
        return 0.0, False
    stamps = pd.to_datetime(frame[date_col])
    # Speed per heartbeat: metres per second divided by beats per minute.
    efficiency = (1000.0 / frame["grade_adjusted_pace_s_per_km"]) / frame["avg_hr"]
    baseline_mask = (stamps > pd.Timestamp(day - timedelta(days=baseline_days))) & (
        stamps <= pd.Timestamp(day)
    )
    recent_mask = baseline_mask & (stamps > pd.Timestamp(day - timedelta(days=recent_days)))
    baseline, recent = efficiency[baseline_mask], efficiency[recent_mask]
    if len(baseline) < 8 or len(recent) < 3:
        return 0.0, False
    sd = float(baseline.std(ddof=0))
    if sd <= 0:
        return 0.0, True
    return float((recent.median() - baseline.median()) / sd), True


def _days_suppressed(
    wellness: pd.DataFrame, hrv: pd.DataFrame, load: pd.DataFrame, day: date, limit: int = 14
) -> int:
    """Consecutive days ending today whose readiness band was amber or red.

    Recomputed rather than remembered: a stored counter would drift out of step
    with a backfill or a corrected night of data.
    """
    streak = 0
    for offset in range(limit):
        band = readiness.readiness(wellness, hrv, load, day=day - timedelta(days=offset)).band
        if band in ("amber", "red"):
            streak += 1
            continue
        break
    return streak


def build_state(
    day: date,
    wellness: pd.DataFrame,
    hrv: pd.DataFrame,
    blended_load: pd.DataFrame,
    weekly_adherence_df: pd.DataFrame,
    planned_week_load: float,
    activities: pd.DataFrame | None = None,
) -> adapt.AthleteState:
    """Build an AthleteState snapshot for *day* from live data frames."""
    r = readiness.readiness(wellness, hrv, blended_load, day=day)
    ctl = atl = tsb = 0.0
    if blended_load is not None and not blended_load.empty:
        eligible = blended_load.loc[blended_load.index <= pd.Timestamp(day)]
        if not eligible.empty:
            last = eligible.iloc[-1]
            ctl, atl, tsb = float(last["ctl"]), float(last["atl"]), float(last["tsb"])
    adher = 1.0
    if weekly_adherence_df is not None and not weekly_adherence_df.empty:
        ratios = weekly_adherence_df["ratio"].dropna()
        if not ratios.empty:
            adher = float(ratios.iloc[-1])
    debt = 0.0
    if wellness is not None and not wellness.empty:
        dates = pd.to_datetime(wellness["date"])
        sd = metrics.sleep_debt(wellness.loc[dates.dt.date <= day])
        if not sd.empty and "debt_h" in sd:
            debt = float(sd["debt_h"].iloc[-1])
    actual_week: float | None = None
    if weekly_adherence_df is not None and not weekly_adherence_df.empty:
        aw = weekly_adherence_df["actual_load"].dropna()
        if not aw.empty:
            actual_week = float(aw.iloc[-1])
    pwl = float(planned_week_load or 0.0)
    ctl_vs_plan = (actual_week / pwl - 1.0) if (actual_week is not None and pwl > 0) else 0.0
    efficiency, efficiency_available = (
        _efficiency_trend(activities, day) if activities is not None else (0.0, False)
    )
    available = ("efficiency_factor",) if efficiency_available else ()
    return adapt.AthleteState(
        day=day,
        readiness_band=r.band,
        readiness_score=r.score if r.score is not None else float("nan"),
        ctl=ctl,
        atl=atl,
        tsb=tsb,
        ctl_vs_plan=ctl_vs_plan,
        adherence_7d=adher,
        hrv_trend=_hrv_trend_z(hrv, day),
        sleep_debt_h=debt,
        efficiency_trend=efficiency,
        days_suppressed=_days_suppressed(wellness, hrv, blended_load, day),
        markers_available=available,
    )
