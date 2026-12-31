"""Normalized multisport load + load-governor guardrails (AHP layer L5).

The dashboard's whole-body CTL is HR-TRIMP-based, which mixes sports of different
physiological cost. Here load is normalized to a common TSS-equivalent: power/pace
TSS where it exists (cycling `tss`), else HR-TRIMP scaled by TRIMP_TO_TSS_SCALE.
Per-sport CTL remains available via metrics.group_ctl; this blend is APPROXIMATE.

Guardrails replace ACWR (rejected: mathematical coupling, no validated causal
threshold — Impellizzeri 2020): a CTL ramp-rate cap, a TSB floor, plus the
versioned monotony metric from metrics.monotony_strain.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from opentrainer.analysis import constants as C
from opentrainer.analysis import metrics


def normalized_daily_load(
    activities: pd.DataFrame,
    trimp_rows: pd.DataFrame,
    trimp_scale: float = C.TRIMP_TO_TSS_SCALE,
) -> pd.DataFrame:
    """Per-activity normalized load in a common TSS-equivalent currency.

    Returns DataFrame[activity_id, date, sport_group, load, method] where
    method ∈ {'tss','trimp_scaled'}. Uses cycling `tss` when present, else scaled TRIMP.
    """
    cols = ["activity_id", "date", "sport_group", "load", "method"]
    if trimp_rows.empty or activities.empty:
        return pd.DataFrame(columns=cols)
    keep = [c for c in ("activity_id", "sport", "tss") if c in activities.columns]
    m = trimp_rows.merge(activities[keep], on="activity_id", how="left")
    has_tss = m["tss"].notna() if "tss" in m.columns else pd.Series(False, index=m.index)
    m["load"] = m["trimp"].astype("float64") * trimp_scale
    m["method"] = "trimp_scaled"
    m.loc[has_tss, "load"] = m.loc[has_tss, "tss"].astype("float64")
    m.loc[has_tss, "method"] = "tss"
    m["sport_group"] = m["sport"].map(C.sport_group)
    m = m.rename(columns={"local_date": "date"})
    return m[cols].reset_index(drop=True)


def blended_load_series(
    normalized_daily: pd.DataFrame,
    ctl_days: int = C.CTL_DAYS,
    atl_days: int = C.ATL_DAYS,
    as_of: date | None = None,
) -> pd.DataFrame:
    """Whole-body CTL/ATL/TSB on the normalized blend (flagged APPROXIMATE).

    Sums per-day normalized load over a continuous daily index, then reuses the
    same EWMA recurrence as metrics.training_load_series. When ``as_of`` is
    supplied, future rows are excluded and zero-load rest days are appended
    through that date so CTL/ATL decay remains current.
    Returns DataFrame[load, ctl, atl, tsb] with a DatetimeIndex.
    """
    if normalized_daily.empty:
        return pd.DataFrame(columns=["load", "ctl", "atl", "tsb"])
    daily = normalized_daily.groupby("date")["load"].sum()
    daily.index = pd.to_datetime(daily.index)
    end = pd.Timestamp(as_of) if as_of is not None else daily.index.max()
    if end < daily.index.min():
        return pd.DataFrame(columns=["load", "ctl", "atl", "tsb"])
    full = pd.date_range(daily.index.min(), end, freq="D")
    daily = daily.reindex(full, fill_value=0.0).astype("float64")
    out = metrics.training_load_series(daily, ctl_days=ctl_days, atl_days=atl_days)
    # Keep the planning API stable; all-time-max percentages belong to the
    # daily analysis view, not the normalized planning series.
    return out.rename(columns={"trimp": "load"})[["load", "ctl", "atl", "tsb"]]


def ramp_guardrail(ctl: pd.Series, cap_pct: float = C.CTL_RAMP_CAP_PCT) -> pd.DataFrame:
    """Week-over-week CTL %change vs cap. Returns DataFrame[ctl_wow_pct, over_ramp]."""
    if ctl.empty:
        return pd.DataFrame(columns=["ctl_wow_pct", "over_ramp"])
    wow = ctl.pct_change(periods=7) * 100.0
    return pd.DataFrame({"ctl_wow_pct": wow, "over_ramp": wow > cap_pct}, index=ctl.index)


def tsb_floor_breached(tsb: pd.Series, floor: float = C.TSB_FLOOR) -> pd.Series:
    """Boolean series: TSB below the form floor (over-fatigued outside planned overload)."""
    if tsb.empty:
        return pd.Series(dtype="bool")
    return tsb < floor
