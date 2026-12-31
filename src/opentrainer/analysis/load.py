"""Pure load analytics extracted from the compatibility metrics facade."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from datetime import date

import numpy as np
import pandas as pd

from opentrainer.analysis import constants as C
from opentrainer.analysis import weeks
from opentrainer.analysis.calculations.trimp import (
    StreamSample,
    average_hr_trimp,
    trimp_from_stream,
)
from opentrainer.analysis.statistics import aggregate_mileage

_MONOTONY_EPS = 1e-6


def trimp(
    duration_s: float,
    avg_hr: float,
    rest_hr: float,
    max_hr: float,
    gender: str = C.DEFAULT_GENDER,
) -> float:
    """Banister TRIMP for one activity.

    ``duration_min * HRr * k * exp(b * HRr)`` with
    ``HRr = (avg_hr - rest_hr) / (max_hr - rest_hr)`` clamped to [0, 1].
    Returns 0.0 on non-positive duration, NaN/absent HR, or ``max_hr <= rest_hr``.
    """
    if (
        duration_s is None
        or max_hr is None
        or rest_hr is None
        or avg_hr is None
        or (isinstance(avg_hr, float) and math.isnan(avg_hr))
        or (isinstance(rest_hr, float) and math.isnan(rest_hr))
        or duration_s <= 0
        or max_hr <= rest_hr
    ):
        return 0.0
    return average_hr_trimp(float(duration_s), float(avg_hr), float(rest_hr), float(max_hr), gender)


def trimp_per_activity(
    activities: pd.DataFrame,
    rest_hr_by_date: pd.Series,
    max_hr: float,
    gender: str = C.DEFAULT_GENDER,
    stream_provider: Callable[[int], Iterable[StreamSample] | None] | None = None,
) -> pd.DataFrame:
    """Vectorized TRIMP per activity.

    `activities` needs columns: activity_id, local_date, duration_s, avg_hr.
    `rest_hr_by_date` maps local_date -> resting HR. Rows with bad inputs get
    TRIMP 0 (kept, so counts/totals stay correct).
    Returns DataFrame[local_date, activity_id, trimp].
    """
    if activities.empty:
        columns = ["local_date", "activity_id", "trimp"]
        if stream_provider is not None:
            columns += ["trimp_method", "coverage", "algorithm_version"]
        return pd.DataFrame(columns=columns)

    if stream_provider is not None:
        rows: list[dict[str, object]] = []
        for row in activities.itertuples(index=False):
            activity_id = int(row.activity_id)
            local_date = row.local_date
            result = trimp_from_stream(
                stream_provider(activity_id),
                duration_s=row.duration_s,
                avg_hr=row.avg_hr,
                rest_hr=rest_hr_by_date.get(local_date),
                max_hr=max_hr,
                gender=gender,
            )
            rows.append(
                {
                    "local_date": local_date,
                    "activity_id": activity_id,
                    "trimp": result.value,
                    "trimp_method": result.method,
                    "coverage": result.coverage,
                    "algorithm_version": result.version,
                }
            )
        return pd.DataFrame(
            rows,
            columns=[
                "local_date",
                "activity_id",
                "trimp",
                "trimp_method",
                "coverage",
                "algorithm_version",
            ],
        )

    # NOTE: vectorized copy of calculations.trimp.average_hr_trimp — the
    # cross-check test in test_trimp_v2.py keeps the two in lockstep.
    k, b = C.TRIMP_COEFF.get(gender or C.DEFAULT_GENDER, C.TRIMP_COEFF[C.DEFAULT_GENDER])
    dur = activities["duration_s"].to_numpy(dtype="float64")
    avg = activities["avg_hr"].to_numpy(dtype="float64")
    rest = activities["local_date"].map(rest_hr_by_date).to_numpy(dtype="float64")

    denom = max_hr - rest
    with np.errstate(invalid="ignore", divide="ignore"):
        hrr = (avg - rest) / denom
    hrr = np.clip(hrr, 0.0, 1.0)
    out = (dur / 60.0) * hrr * k * np.exp(b * hrr)

    bad = np.isnan(avg) | np.isnan(rest) | np.isnan(dur) | (dur <= 0) | (denom <= 0)
    out = np.where(bad, 0.0, out)
    return pd.DataFrame(
        {
            "local_date": activities["local_date"].to_numpy(),
            "activity_id": activities["activity_id"].to_numpy(),
            "trimp": out,
        }
    )


def daily_trimp_series(
    trimp_rows: pd.DataFrame,
    start: date | None = None,
    end: date | None = None,
) -> pd.Series:
    """Sum TRIMP per local_date over a CONTINUOUS daily index (rest days = 0).

    The continuous index is what makes the CTL/ATL EWMA correct.
    """
    if trimp_rows.empty:
        if start is None or end is None or start > end:
            return pd.Series(dtype="float64")
        return pd.Series(0.0, index=pd.date_range(start, end, freq="D"), dtype="float64")
    daily = trimp_rows.groupby("local_date")["trimp"].sum()
    daily.index = pd.to_datetime(daily.index)
    lo = pd.Timestamp(start) if start else daily.index.min()
    hi = pd.Timestamp(end) if end else daily.index.max()
    if hi < lo:
        return pd.Series(dtype="float64")
    full = pd.date_range(lo, hi, freq="D")
    return daily.reindex(full, fill_value=0.0).astype("float64")


def training_load_series(
    daily_trimp: pd.Series,
    ctl_days: int = C.CTL_DAYS,
    atl_days: int = C.ATL_DAYS,
    seed: float | None = None,
    all_time_max_ctl: float | None = None,
    all_time_max_atl: float | None = None,
) -> pd.DataFrame:
    """CTL / ATL / TSB from a continuous daily TRIMP series.

    Exact recurrence ``x_t = x_{t-1} + (trimp_t - x_{t-1}) / tau``.
    Seed defaults to the first day's TRIMP (CTL_0 = ATL_0 = trimp_0).
    Returns DataFrame[trimp, ctl, atl, tsb, ctl_pct_all_time_max,
    atl_pct_all_time_max] indexed like `daily_trimp`. If explicit all-time
    maxima are not supplied, maxima are derived from the input series.
    """
    columns = [
        "trimp",
        "ctl",
        "atl",
        "tsb",
        "ctl_pct_all_time_max",
        "atl_pct_all_time_max",
    ]
    if daily_trimp.empty:
        return pd.DataFrame(columns=columns)
    vals = daily_trimp.to_numpy(dtype="float64")
    n = len(vals)
    ctl = np.empty(n)
    atl = np.empty(n)
    seed_v = vals[0] if seed is None else seed
    prev_c = prev_a = seed_v
    for i in range(n):
        prev_c = prev_c + (vals[i] - prev_c) / ctl_days
        prev_a = prev_a + (vals[i] - prev_a) / atl_days
        ctl[i] = prev_c
        atl[i] = prev_a
    # Seed convention: day-0 output equals the seed (first TRIMP), not one step in.
    if seed is None:
        ctl[0] = atl[0] = vals[0]

    def percentage_of_max(values: np.ndarray, explicit_max: float | None) -> np.ndarray:
        max_value = explicit_max
        if max_value is None:
            finite = values[np.isfinite(values)]
            max_value = float(finite.max()) if finite.size else 0.0
        if not math.isfinite(float(max_value)) or max_value <= 0:
            return np.zeros(len(values), dtype="float64")
        return values / float(max_value) * 100.0

    return pd.DataFrame(
        {
            "trimp": vals,
            "ctl": ctl,
            "atl": atl,
            "tsb": ctl - atl,
            "ctl_pct_all_time_max": percentage_of_max(ctl, all_time_max_ctl),
            "atl_pct_all_time_max": percentage_of_max(atl, all_time_max_atl),
        },
        index=daily_trimp.index,
    )


def legacy_monotony_strain(daily_trimp: pd.Series, window: int = C.MONOTONY_WINDOW) -> pd.DataFrame:
    """Legacy Foster-style monotony/strain retained for comparison only."""
    if daily_trimp.empty:
        return pd.DataFrame(columns=["monotony", "weekly_load", "strain"])
    roll = daily_trimp.rolling(window)
    mean = roll.mean()
    std = roll.std(ddof=0)
    weekly = roll.sum()
    monotony = mean / (std + _MONOTONY_EPS)
    return pd.DataFrame(
        {"monotony": monotony, "weekly_load": weekly, "strain": weekly * monotony},
        index=daily_trimp.index,
    )


def monotony_strain(daily_trimp: pd.Series, window: int = C.MONOTONY_WINDOW) -> pd.DataFrame:
    """Versioned monotony/strain default for free-core calculations.

    ``monotony = mean / (population_std + mean)`` and
    ``strain = weekly_load * monotony / 0.5``. Empty or all-zero windows return
    zero rather than infinity. Incomplete rolling windows remain unknown.
    """
    if daily_trimp.empty:
        return pd.DataFrame(columns=["monotony", "weekly_load", "strain"])
    roll = daily_trimp.rolling(window)
    mean = roll.mean()
    std = roll.std(ddof=0)
    weekly = roll.sum()
    denominator = std + mean
    monotony = mean.div(denominator).mask(denominator <= 0, 0.0)
    strain = weekly * monotony / C.MONOTONY_STRAIN_SCALE
    return pd.DataFrame(
        {"monotony": monotony, "weekly_load": weekly, "strain": strain},
        index=daily_trimp.index,
    )


def ac_ratio(load: pd.DataFrame) -> pd.Series:
    """Acute:Chronic workload ratio = ATL/CTL per day (NaN where CTL==0)."""
    if load.empty or "atl" not in load or "ctl" not in load:
        return pd.Series(dtype="float64")
    return load["atl"] / load["ctl"].replace(0, np.nan)


def injury_risk_band(ac: float) -> str:
    """Map an A:C ratio to a risk band label (see constants.AC_BANDS)."""
    if ac is None or (isinstance(ac, float) and math.isnan(ac)):
        return "unknown"
    for lo, hi, label in C.AC_BANDS:
        if lo <= ac < hi:
            return label
    return "high_risk"


def ac_workload_band(ac: float | None) -> str:
    """Describe A:C as a workload band without making an injury claim."""
    if ac is None or (isinstance(ac, float) and math.isnan(ac)):
        return "unknown"
    for lo, hi, label in C.AC_WORKLOAD_BANDS:
        if lo <= ac < hi:
            return label
    return "high_load"


def easy_trimp(
    atl: float,
    ctl: float,
    lam_a: float = C.EASY_TRIMP_LAMBDA_A,
    lam_c: float = C.EASY_TRIMP_LAMBDA_C,
) -> float:
    """Max TRIMP tomorrow that keeps TSB at 0: (ATL(1-λa) - CTL(1-λc))/(λc-λa)."""
    return (atl * (1 - lam_a) - ctl * (1 - lam_c)) / (lam_c - lam_a)


def relative_trimp(trimp_rows: pd.DataFrame, activities: pd.DataFrame) -> pd.DataFrame:
    """TRIMP per training hour. Returns [activity_id, trimp, hours, rel_trimp]."""
    if trimp_rows.empty:
        return pd.DataFrame(columns=["activity_id", "trimp", "hours", "rel_trimp"])
    m = trimp_rows.merge(activities[["activity_id", "duration_s"]], on="activity_id", how="left")
    m["hours"] = m["duration_s"] / 3600.0
    m["rel_trimp"] = np.where(m["hours"] > 0, m["trimp"] / m["hours"], np.nan)
    return m[["activity_id", "trimp", "hours", "rel_trimp"]]


def weekly_summary(
    activities: pd.DataFrame,
    trimp_rows: pd.DataFrame,
    as_of: date | None = None,
    week_start: weeks.WeekStart = weeks.DEFAULT_WEEK_START,
) -> pd.DataFrame:
    """Per-week totals + TRIMP ramp, for the Weekly Report page.

    Weeks break where ``week_start`` says (same convention as aggregate_mileage,
    which anchors on the day a week ends). Returns DataFrame
    indexed by week end with [distance_km, moving_time_h, count, trimp,
    ramp_pct, ramp_flag]. ramp_pct = week-over-week TRIMP change %;
    ramp_flag marks RAMP_WARN_WEEKS+ consecutive weeks above RAMP_WARN_PCT.
    """
    cols = ["distance_km", "moving_time_h", "count", "trimp", "ramp_pct", "ramp_flag"]
    if activities.empty:
        return pd.DataFrame(columns=cols)
    acts = activities
    tr = trimp_rows
    if as_of is not None:
        acts = acts[acts["local_date"] <= as_of]
        tr = tr[tr["local_date"] <= as_of] if not tr.empty else tr
    if acts.empty:
        return pd.DataFrame(columns=cols)
    end_freq = weeks.week_end_freq(week_start)
    base = aggregate_mileage(acts, freq="W", moving_avg=None, week_start=week_start)
    if as_of is not None:
        current_week_end = pd.Timestamp(weeks.week_end_of(as_of, week_start))
        full_weeks = pd.date_range(base.index.min(), current_week_end, freq=end_freq)
        base = base.reindex(full_weeks, fill_value=0.0)

    if tr.empty:
        trimp = pd.Series(0.0, index=base.index)
    else:
        t = tr.copy()
        t["dt"] = pd.to_datetime(t["local_date"])
        trimp = t.set_index("dt")["trimp"].resample(end_freq).sum()
        trimp = trimp.reindex(base.index, fill_value=0.0)

    prev = trimp.shift(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        ramp = (trimp - prev) / prev * 100.0
    ramp[prev <= 0] = np.nan

    above = (ramp > C.RAMP_WARN_PCT).astype(int)
    streak = above.groupby((above == 0).cumsum()).cumsum()
    flag = streak >= C.RAMP_WARN_WEEKS

    return pd.DataFrame(
        {
            "distance_km": base["distance_km"],
            "moving_time_h": base["moving_time_h"],
            "count": base["count"],
            "trimp": trimp,
            "ramp_pct": ramp,
            "ramp_flag": flag,
        }
    )


def weekly_group_summary(
    activities: pd.DataFrame,
    trimp_rows: pd.DataFrame,
    as_of: date | None = None,
    week_start: weeks.WeekStart = weeks.DEFAULT_WEEK_START,
) -> pd.DataFrame:
    """Per-week totals per sport group (long format), for stacked load charts.

    Same week convention as weekly_summary. Returns
    DataFrame[week_end, group, trimp, distance_km, moving_time_h, count].
    """
    cols = ["week_end", "group", "trimp", "distance_km", "moving_time_h", "count"]
    if activities.empty:
        return pd.DataFrame(columns=cols)
    acts = activities
    tr = trimp_rows
    if as_of is not None:
        acts = acts[acts["local_date"] <= as_of]
        tr = tr[tr["local_date"] <= as_of] if not tr.empty else tr
    if acts.empty:
        return pd.DataFrame(columns=cols)
    df = acts.copy()
    df["group"] = df["sport"].map(C.sport_group)
    df["dt"] = pd.to_datetime(df["local_date"])
    base = (
        df.set_index("dt")
        .groupby([pd.Grouper(freq=weeks.week_end_freq(week_start)), "group"])
        .agg(
            distance_m=("distance_m", "sum"),
            duration_s=("duration_s", "sum"),
            count=("group", "size"),
        )
    )
    out = pd.DataFrame(
        {
            "distance_km": base["distance_m"] / 1000.0,
            "moving_time_h": base["duration_s"] / 3600.0,
            "count": base["count"],
        }
    )
    if tr.empty:
        out["trimp"] = 0.0
    else:
        t = tr.merge(acts[["activity_id", "sport"]], on="activity_id", how="left")
        t["group"] = t["sport"].map(C.sport_group)
        t["dt"] = pd.to_datetime(t["local_date"])
        weekly = (
            t.set_index("dt")
            .groupby([pd.Grouper(freq=weeks.week_end_freq(week_start)), "group"])["trimp"]
            .sum()
        )
        out["trimp"] = weekly.reindex(out.index, fill_value=0.0)
    out = out.reset_index().rename(columns={"dt": "week_end"})
    return out[cols]


def group_ctl(
    activities: pd.DataFrame,
    trimp_rows: pd.DataFrame,
    ctl_days: int = C.CTL_DAYS,
    as_of: date | None = None,
) -> pd.DataFrame:
    """Per-group CTL (sport-specific chronic load), one column per group present.

    Each group's daily TRIMP is reindexed over the GLOBAL date range so the
    EWMA sees rest days; without the shared continuous index a sparse group's
    CTL would never decay. Whole-body fatigue stays with training_load_series.
    """
    if trimp_rows.empty or activities.empty:
        return pd.DataFrame()
    acts = activities
    tr = trimp_rows
    if as_of is not None:
        acts = acts[acts["local_date"] <= as_of]
        tr = tr[tr["local_date"] <= as_of]
    if tr.empty or acts.empty:
        return pd.DataFrame()
    t = tr.merge(acts[["activity_id", "sport"]], on="activity_id", how="left")
    t["group"] = t["sport"].map(C.sport_group)
    start = t["local_date"].min()
    end = as_of if as_of is not None else t["local_date"].max()
    out: dict[str, pd.Series] = {}
    for grp in C.GROUP_ORDER:
        rows = t[t["group"] == grp]
        if rows.empty:
            continue
        daily = daily_trimp_series(rows, start=start, end=end)
        out[grp] = training_load_series(daily, ctl_days=ctl_days)["ctl"]
    return pd.DataFrame(out)


def tss_weekly(activities: pd.DataFrame) -> pd.DataFrame:
    """Weekly cycling TSS/IF + coverage, indexed by week end (Sunday).

    coverage = TSS-bearing rides / all cycle rides that week. Outdoor rides
    carry no power-derived TSS, so low coverage flags weeks where the TSS
    total understates real cycling load.
    Returns DataFrame[week; tss, if_mean, rides, tss_coverage].
    """
    cols = ["tss", "if_mean", "rides", "tss_coverage"]
    if activities.empty:
        return pd.DataFrame(columns=cols)
    c = activities[activities["sport"].isin(C.CYCLE_SPORTS)].copy()
    if c.empty:
        return pd.DataFrame(columns=cols)
    c["dt"] = pd.to_datetime(c["local_date"])
    g = (
        c.set_index("dt")
        .resample("W")
        .agg(
            tss=("tss", "sum"),
            if_mean=("intensity_factor", "mean"),
            rides=("sport", "size"),
            tss_rides=("tss", "count"),
        )
    )
    g = g[g["rides"] > 0]
    g["tss_coverage"] = g["tss_rides"] / g["rides"]
    return g[cols]


def zone_time_weekly(
    zones: pd.DataFrame, sports: frozenset[str] | None = C.RUN_SPORTS
) -> pd.DataFrame:
    """Weekly hours per HR zone from per-activity zone rows.

    Input: load_all_hr_zones frame [activity_id, sport, duration_s, local_date,
    zone_index, time_s]. Filtered to `sports` by default — cycling zone minutes
    would pollute a runner's intensity-discipline picture (pass None for all).
    Returns DataFrame indexed by week end (Sunday), one column per zone index,
    values in hours.
    """
    if zones.empty:
        return pd.DataFrame()
    z = zones if sports is None else zones[zones["sport"].isin(sports)]
    if z.empty:
        return pd.DataFrame()
    z = z.copy()
    z["dt"] = pd.to_datetime(z["local_date"])
    g = z.set_index("dt").groupby([pd.Grouper(freq="W"), "zone_index"])["time_s"].sum()
    wide = g.unstack("zone_index").fillna(0.0) / 3600.0
    wide.columns = [int(c) for c in wide.columns]
    return wide


def intensity_split(
    zones: pd.DataFrame,
    activities: pd.DataFrame,
    sports: frozenset[str] | None = C.RUN_SPORTS,
    easy_zones: tuple[int, ...] = (1, 2),
) -> pd.DataFrame:
    """Weekly easy/hard intensity split + zone-data coverage.

    Binary split at VT1 ~ top of Z2 (Seiler): easy = Z1-2, hard = Z3-5. Z3 must
    be assigned to a side or the 80/20 guide is uninterpretable. `coverage` =
    zone-recorded time / total training time that week, so sparse zone data
    reads as low coverage instead of fake polarization.
    Returns DataFrame[week; easy_h, hard_h, easy_pct, hard_pct, coverage].
    """
    cols = ["easy_h", "hard_h", "easy_pct", "hard_pct", "coverage"]
    weekly = zone_time_weekly(zones, sports)
    if weekly.empty:
        return pd.DataFrame(columns=cols)
    easy = weekly[[c for c in weekly.columns if c in easy_zones]].sum(axis=1)
    hard = weekly[[c for c in weekly.columns if c not in easy_zones]].sum(axis=1)
    tot = easy + hard
    with np.errstate(invalid="ignore", divide="ignore"):
        easy_pct = np.where(tot > 0, easy / tot * 100.0, np.nan)
        hard_pct = np.where(tot > 0, hard / tot * 100.0, np.nan)

    acts = activities if sports is None else activities[activities["sport"].isin(sports)]
    if acts.empty:
        coverage = pd.Series(np.nan, index=weekly.index)
    else:
        a = acts.copy()
        a["dt"] = pd.to_datetime(a["local_date"])
        total_h = a.set_index("dt")["duration_s"].resample("W").sum() / 3600.0
        total_h = total_h.reindex(weekly.index)
        with np.errstate(invalid="ignore", divide="ignore"):
            coverage = (tot / total_h).clip(upper=1.0)

    return pd.DataFrame(
        {
            "easy_h": easy,
            "hard_h": hard,
            "easy_pct": easy_pct,
            "hard_pct": hard_pct,
            "coverage": coverage,
        },
        index=weekly.index,
    )
