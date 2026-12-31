"""Pure statistics analytics extracted from the compatibility metrics facade."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from opentrainer.analysis import constants as C
from opentrainer.analysis import weeks
from opentrainer.analysis.fitness import pbs_by_distance


def records_table(
    runs: pd.DataFrame,
    distances: tuple[C.RaceDistance, ...] = C.EXTENDED_DISTANCES,
) -> pd.DataFrame:
    """PBs across the extended distance set (1k/3k/5k/10k/15k/HM/M)."""
    return pbs_by_distance(runs, distances)


def aggregate_mileage(
    activities: pd.DataFrame,
    freq: str = "W",
    moving_avg: int | None = 4,
    week_start: weeks.WeekStart = weeks.DEFAULT_WEEK_START,
) -> pd.DataFrame:
    """Period totals (distance_km, moving_time_h, count) + rolling moving average.

    freq: 'W' weekly, 'M' monthly, 'Y' yearly. Index is the period end.
    ``week_start`` decides where a weekly period breaks; pandas anchors weeks on
    the day they END, so a Monday-start week is `W-SUN`.
    """
    cols = ["distance_km", "moving_time_h", "count", "ma_distance_km", "ma_moving_time_h"]
    if activities.empty:
        return pd.DataFrame(columns=cols)
    df = activities.copy()
    df["dt"] = pd.to_datetime(df["local_date"])
    df = df.set_index("dt").sort_index()
    rule = {"W": weeks.week_end_freq(week_start), "M": "ME", "Y": "YE"}.get(freq, freq)
    g = df.resample(rule).agg(
        distance_m=("distance_m", "sum"),
        duration_s=("duration_s", "sum"),
        count=("distance_m", "size"),
    )
    out = pd.DataFrame(
        {
            "distance_km": g["distance_m"] / 1000.0,
            "moving_time_h": g["duration_s"] / 3600.0,
            "count": g["count"],
        }
    )
    win = moving_avg or 1
    out["ma_distance_km"] = out["distance_km"].rolling(win, min_periods=1).mean()
    out["ma_moving_time_h"] = out["moving_time_h"].rolling(win, min_periods=1).mean()
    return out


def sport_distribution(activities: pd.DataFrame) -> pd.DataFrame:
    """Per-sport count, distance_km, moving_time_h and distance share %."""
    cols = ["sport", "count", "distance_km", "moving_time_h", "share_pct"]
    if activities.empty:
        return pd.DataFrame(columns=cols)
    g = activities.groupby("sport").agg(
        count=("sport", "size"),
        distance_m=("distance_m", "sum"),
        duration_s=("duration_s", "sum"),
    )
    g["distance_km"] = g["distance_m"] / 1000.0
    g["moving_time_h"] = g["duration_s"] / 3600.0
    total = g["distance_km"].sum()
    g["share_pct"] = (g["distance_km"] / total * 100.0) if total > 0 else 0.0
    return g.reset_index()[cols].sort_values("distance_km", ascending=False)


def group_distribution(activities: pd.DataFrame) -> pd.DataFrame:
    """Per-sport-group count, distance_km, moving_time_h and distance share %.

    Rows follow GROUP_ORDER (groups absent from the data omitted).
    """
    cols = ["group", "count", "distance_km", "moving_time_h", "share_pct"]
    if activities.empty:
        return pd.DataFrame(columns=cols)
    df = activities.copy()
    df["group"] = df["sport"].map(C.sport_group)
    g = df.groupby("group").agg(
        count=("group", "size"),
        distance_m=("distance_m", "sum"),
        duration_s=("duration_s", "sum"),
    )
    g["distance_km"] = g["distance_m"] / 1000.0
    g["moving_time_h"] = g["duration_s"] / 3600.0
    total = g["distance_km"].sum()
    g["share_pct"] = (g["distance_km"] / total * 100.0) if total > 0 else 0.0
    g = g.reindex([grp for grp in C.GROUP_ORDER if grp in g.index])
    return g.reset_index()[cols]


@dataclass(frozen=True)
class Streaks:
    current: int
    longest: int
    longest_start: date | None
    longest_end: date | None


def streaks(activities: pd.DataFrame, today: date) -> Streaks:
    """Consecutive-day activity streaks. `current` counts back from today."""
    if activities.empty:
        return Streaks(0, 0, None, None)
    days = sorted(set(activities["local_date"]))
    longest = cur = 1
    seg_start = best_start = best_end = days[0]
    for i in range(1, len(days)):
        if (days[i] - days[i - 1]).days == 1:
            cur += 1
        else:
            cur, seg_start = 1, days[i]
        if cur > longest:
            longest, best_start, best_end = cur, seg_start, days[i]
    dayset = set(days)
    current, d = 0, today
    while d in dayset:
        current += 1
        d = d - timedelta(days=1)
    return Streaks(current=current, longest=longest, longest_start=best_start, longest_end=best_end)


def calendar_matrix(
    activities: pd.DataFrame, metric: str = "distance_m", year: int | None = None
) -> pd.DataFrame:
    """Per-day metric sum for a calendar heatmap.

    Returns [date, value, iso_week, weekday] (weekday 0=Mon). Filters to `year`.
    """
    cols = ["date", "value", "iso_week", "weekday"]
    if activities.empty:
        return pd.DataFrame(columns=cols)
    df = activities.copy()
    if year is not None:
        df = df[df["local_date"].map(lambda d: d.year) == year]
    if df.empty:
        return pd.DataFrame(columns=cols)
    g = df.groupby("local_date")[metric].sum().reset_index()
    g.columns = ["date", "value"]
    dt = pd.to_datetime(g["date"])
    g["iso_week"] = dt.dt.isocalendar().week.to_numpy()
    g["weekday"] = dt.dt.dayofweek.to_numpy()
    return g


def season_compare(
    activities: pd.DataFrame,
    by: str = "year",
    metric: str = "distance_m",
    scale: float = 1000.0,
) -> pd.DataFrame:
    """Cumulative metric by day-of-year per year, for YoY overlay.

    `scale` divides the cumulative sum (1000 → m to km, 3600 → s to h).
    Returns [year, day_of_year, cumulative].
    """
    cols = ["year", "day_of_year", "cumulative"]
    if activities.empty:
        return pd.DataFrame(columns=cols)
    df = activities.copy()
    dt = pd.to_datetime(df["local_date"])
    df["year"] = dt.dt.year.to_numpy()
    df["day_of_year"] = dt.dt.dayofyear.to_numpy()
    daily = df.groupby(["year", "day_of_year"])[metric].sum().reset_index()
    daily = daily.sort_values(["year", "day_of_year"])
    daily["cumulative"] = daily.groupby("year")[metric].cumsum() / scale
    return daily[cols]


_WEEKDAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def histogram_bins(
    df: pd.DataFrame,
    value_col: str,
    group_by: str = "week",
    date_col: str = "local_date",
) -> pd.DataFrame:
    """Sum `value_col` grouped by week / month / weekday / sport. Returns [bucket, value]."""
    if df.empty:
        return pd.DataFrame(columns=["bucket", "value"])
    d = df.copy()
    if group_by == "sport":
        g = d.groupby("sport")[value_col].sum()
        return pd.DataFrame({"bucket": g.index.astype(str), "value": g.to_numpy()})
    dt = pd.to_datetime(d[date_col])
    if group_by == "weekday":
        d["_b"] = dt.dt.dayofweek.map(dict(enumerate(_WEEKDAY_ORDER)))
        g = d.groupby("_b")[value_col].sum()
        g = g.reindex([w for w in _WEEKDAY_ORDER if w in g.index])
    elif group_by == "month":
        d["_b"] = dt.dt.strftime("%Y-%m")
        g = d.groupby("_b")[value_col].sum().sort_index()
    else:  # week
        d["_b"] = dt.dt.strftime("%Y-W%V")
        g = d.groupby("_b")[value_col].sum().sort_index()
    return pd.DataFrame({"bucket": list(g.index), "value": g.to_numpy()})


def _period_window(
    period: str,
    today: date,
    week_start: weeks.WeekStart = weeks.DEFAULT_WEEK_START,
) -> tuple[date, date]:
    if period == "week":
        start = weeks.week_start_of(today, week_start)
        return start, start + timedelta(days=6)
    if period == "month":
        start = today.replace(day=1)
        nxt = (start + timedelta(days=32)).replace(day=1)
        return start, nxt - timedelta(days=1)
    if period == "year":
        return date(today.year, 1, 1), date(today.year, 12, 31)
    raise ValueError(f"unknown period: {period}")


def period_totals(
    activities: pd.DataFrame,
    trimp_rows: pd.DataFrame,
    period: str,
    today: date,
) -> dict[str, object]:
    """Aggregate distance/time/count/calories/TRIMP for the current week/month/year.

    Activity count excludes zero-duration placeholder rows.
    """
    lo, hi = _period_window(period, today)
    a = activities[(activities["local_date"] >= lo) & (activities["local_date"] <= hi)]
    a_real = a[a["duration_s"] > 0]
    t = trimp_rows[(trimp_rows["local_date"] >= lo) & (trimp_rows["local_date"] <= hi)]
    return {
        "period": period,
        "start": lo,
        "end": hi,
        "count": int(len(a_real)),
        "distance_km": float(a["distance_m"].fillna(0).sum() / 1000.0),
        "moving_time_h": float(a["duration_s"].fillna(0).sum() / 3600.0),
        "calories": float(a["calories"].fillna(0).sum()) if "calories" in a else 0.0,
        "trimp": float(t["trimp"].sum()) if not t.empty else 0.0,
    }


def climb_metrics(activities: pd.DataFrame, sports: frozenset[str]) -> pd.DataFrame:
    """Per-activity climb profile for hike/trail sports.

    Ascent rate is computed from elevation_gain_m / duration — the stored
    avg_ascent_rate_m_per_h column is entirely NULL in practice. Drops rows
    without elevation or with non-positive duration.
    Returns DataFrame[local_date, activity_id, sport, distance_km, duration_h,
    elevation_gain_m, ascent_rate_m_per_h].
    """
    cols = [
        "local_date",
        "activity_id",
        "sport",
        "distance_km",
        "duration_h",
        "elevation_gain_m",
        "ascent_rate_m_per_h",
    ]
    if activities.empty:
        return pd.DataFrame(columns=cols)
    df = activities[activities["sport"].isin(sports)].copy()
    df = df[(df["duration_s"] > 0) & df["elevation_gain_m"].notna()]
    if df.empty:
        return pd.DataFrame(columns=cols)
    df["distance_km"] = df["distance_m"] / 1000.0
    df["duration_h"] = df["duration_s"] / 3600.0
    df["ascent_rate_m_per_h"] = df["elevation_gain_m"] / df["duration_h"]
    return df[cols].sort_values("local_date").reset_index(drop=True)
