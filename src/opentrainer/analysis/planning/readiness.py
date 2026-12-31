"""Daily readiness composite (AHP layer L6).

Transparent z-scores vs a personal rolling baseline. HRV (7-day rolling mean of the
nightly value) is PRIMARY, gated by a smallest-worthwhile-change band; resting HR,
sleep, body battery and TSB are secondary; RPE is used only if present (never imputed).
Output is a band (green/amber/red) that biases TODAY's session only — it never
rewrites the macro plan (Kiely: plan = hypothesis, response = data).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from opentrainer.analysis import constants as C


@dataclass(frozen=True)
class ReadinessScore:
    band: str             # "green" | "amber" | "red" | "unknown"
    score: float | None   # composite z; None when current inputs are insufficient
    components: dict[str, float]   # per-input z-score (transparent)
    drivers: list[str]             # inputs that pushed readiness down


def _series_to(df: pd.DataFrame | None, value_col: str) -> pd.Series:
    if df is None or df.empty or "date" not in df or value_col not in df:
        return pd.Series(dtype="float64")
    s = df[["date", value_col]].dropna()
    if s.empty:
        return pd.Series(dtype="float64")
    out = s.set_index(pd.to_datetime(s["date"]))[value_col].astype("float64").sort_index()
    return out


def _z_on(
    day: date,
    series: pd.Series,
    baseline_days: int,
    invert: bool = False,
    max_age_days: int = 1,
) -> float | None:
    """z of the latest value (≤ day) vs the rolling baseline mean/SD. None if too sparse."""
    if series.empty:
        return None
    hist = series[series.index <= pd.Timestamp(day)]
    if len(hist) < 3:
        return None
    if (pd.Timestamp(day) - pd.Timestamp(hist.index[-1])).days > max_age_days:
        return None
    base = hist.iloc[-baseline_days:]
    mu, sd = base.mean(), base.std(ddof=0)
    if sd == 0 or pd.isna(sd):
        return 0.0
    z = (hist.iloc[-1] - mu) / sd
    return float(-z if invert else z)


def readiness(
    wellness: pd.DataFrame,
    hrv: pd.DataFrame,
    load: pd.DataFrame,
    day: date,
    baseline_days: int = C.READINESS_BASELINE_DAYS,
    swc_k: float = C.READINESS_SWC_K,
    roll: int = C.READINESS_HRV_ROLL,
    max_age_days: int = 1,
) -> ReadinessScore:
    comp: dict[str, float] = {}
    drivers: list[str] = []

    # --- PRIMARY: HRV rolling mean vs personal baseline & SWC band ---
    hrv_band = "green"
    hrv_s = _series_to(hrv, "last_night_avg_ms")
    if not hrv_s.empty:
        hist = hrv_s[hrv_s.index <= pd.Timestamp(day)]
        timely = (
            not hist.empty
            and (pd.Timestamp(day) - pd.Timestamp(hist.index[-1])).days <= max_age_days
        )
        rmean = hist.rolling(roll, min_periods=3).mean().dropna() if timely else pd.Series()
        if len(rmean) >= 3:
            base = rmean.iloc[-baseline_days:]
            mu, sd = base.mean(), base.std(ddof=0)
            if pd.isna(sd):
                pass
            elif sd == 0:
                # Perfectly stable history: z = 0, band stays green, still record it
                comp["hrv"] = 0.0
            else:
                comp["hrv"] = float((rmean.iloc[-1] - mu) / sd)
                swc = swc_k * sd
                below = rmean.iloc[-2:] < (mu - swc)
                if len(below) >= 2 and bool(below.all()):
                    hrv_band = "red"
                elif rmean.iloc[-1] < (mu - swc):
                    hrv_band = "amber"
                if comp["hrv"] < -0.5:
                    drivers.append("hrv")

    # --- SECONDARY: z vs baseline (rhr inverted; high RHR = less ready) ---
    secondary = {
        "rhr": _z_on(
            day, _series_to(wellness, "resting_hr"), baseline_days,
            invert=True, max_age_days=max_age_days,
        ),
        "sleep": _z_on(
            day, _series_to(wellness, "sleep_score"), baseline_days,
            max_age_days=max_age_days,
        ),
        "body_battery": _z_on(
            day, _series_to(wellness, "body_battery_high"), baseline_days,
            max_age_days=max_age_days,
        ),
        "tsb": _z_on(
            day,
            load["tsb"] if (not load.empty and "tsb" in load) else pd.Series(dtype="float64"),
            baseline_days,
            max_age_days=max_age_days,
        ),
    }
    down = 0
    for name, z in secondary.items():
        if z is None:
            continue
        comp[name] = z
        if z < -1.0:
            down += 1
            drivers.append(name)

    # --- OPTIONAL: RPE, only when present (never imputed) ---
    z_rpe = _z_on(
        day, _series_to(wellness, "rpe"), baseline_days,
        invert=True, max_age_days=max_age_days,
    )
    if z_rpe is not None:
        comp["rpe"] = z_rpe
        if z_rpe < -1.0:
            down += 1
            drivers.append("rpe")

    # --- BAND SYNTHESIS ---
    # Load/form alone cannot establish today's recovery. Require either the
    # primary HRV signal or at least two current secondary recovery signals.
    recovery_inputs = {"rhr", "sleep", "body_battery", "rpe"}.intersection(comp)
    if "hrv" not in comp and len(recovery_inputs) < 2:
        return ReadinessScore(
            band="unknown", score=None, components=comp,
            drivers=["insufficient_current_data"],
        )
    z_hrv = comp.get("hrv")
    if hrv_band == "red" or (z_hrv is not None and z_hrv < -1.0 and down >= 1):
        band = "red"
    elif hrv_band == "amber" or down >= 2:
        band = "amber"
    else:
        band = "green"

    # --- TRANSPARENT COMPOSITE (HRV weighted 2x) ---
    weights = {"hrv": 2.0}
    den = sum(weights.get(k, 1.0) for k in comp)
    score = sum(weights.get(k, 1.0) * v for k, v in comp.items()) / den
    return ReadinessScore(band=band, score=float(score), components=comp, drivers=drivers)
