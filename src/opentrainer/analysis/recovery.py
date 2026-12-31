"""Pure recovery analytics extracted from the compatibility metrics facade."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from opentrainer.analysis import constants as C


@dataclass(frozen=True)
class RecoveryStatus:
    score: float | None  # 0..100; None when current inputs are insufficient
    light: str  # "green" | "yellow" | "red" | "unknown"
    components: dict[str, float]  # available per-input subscores; never imputed
    source_dates: dict[str, date] = field(default_factory=dict)
    freshness: dict[str, str] = field(default_factory=dict)
    missing_reasons: tuple[str, ...] = ()
    subjective: dict[str, float] = field(default_factory=dict)
    active_health_events: tuple[dict[str, object], ...] = ()
    algorithm_version: str = C.RECOVERY_ALGORITHM_VERSION


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def recovery_status(
    wellness: pd.DataFrame,
    hrv: pd.DataFrame,
    load: pd.DataFrame,
    as_of: date | None = None,
    weights: dict[str, float] | None = None,
    max_age_days: int = 1,
    *,
    daily_notes: pd.DataFrame | None = None,
    health_events: pd.DataFrame | None = None,
) -> RecoveryStatus:
    """Transparent weighted recovery composite with provenance and context.

    Missing or stale inputs are omitted rather than imputed to a neutral 50.
    At least two current physiological inputs (RHR, HRV, sleep) are required
    for a traffic light. Daily notes are optional subjective context, and
    health events are returned as context only; neither changes the score.
    """
    weights = weights or C.RECOVERY_WEIGHTS
    as_of = as_of or date.today()
    comp: dict[str, float] = {}
    source_dates: dict[str, date] = {}
    freshness: dict[str, str] = {}
    missing: list[str] = []

    def latest_dated(
        df: pd.DataFrame | None,
    ) -> tuple[pd.Series | None, date | None, str]:
        if df is None or df.empty or "date" not in df:
            return None, None, "missing"
        dates = pd.to_datetime(df["date"], errors="coerce")
        mask = dates.notna() & dates.dt.date.le(as_of)
        if not mask.any():
            return None, None, "missing"
        eligible = df.loc[mask].copy()
        eligible["_source_date"] = dates.loc[mask].dt.date.to_numpy()
        row = eligible.sort_values("_source_date").iloc[-1]
        source_date = row["_source_date"]
        age = (as_of - source_date).days
        return row, source_date, "current" if age <= max_age_days else "stale"

    def latest_indexed(
        df: pd.DataFrame | None,
    ) -> tuple[pd.Series | None, date | None, str]:
        if df is None or df.empty or "atl" not in df:
            return None, None, "missing"
        dates = pd.to_datetime(df.index, errors="coerce")
        positions = [
            pos
            for pos, timestamp in enumerate(dates)
            if not pd.isna(timestamp) and timestamp.date() <= as_of
        ]
        if not positions:
            return None, None, "missing"
        position = max(positions, key=lambda pos: dates[pos])
        source_date = dates[position].date()
        age = (as_of - source_date).days
        return df.iloc[position], source_date, "current" if age <= max_age_days else "stale"

    def record_state(name: str, source_date: date | None, state: str) -> None:
        freshness[name] = state
        if source_date is not None:
            source_dates[name] = source_date
        if state != "current":
            missing.append(f"{name}:{state}")

    w, w_date, w_state = latest_dated(wellness)
    h, h_date, h_state = latest_dated(hrv)
    load_row, load_date, load_state = latest_indexed(load)
    for name in ("rhr", "sleep"):
        record_state(name, w_date, w_state)
    record_state("hrv", h_date, h_state)
    record_state("atl", load_date, load_state)

    rhr = w.get("resting_hr") if w is not None and w_state == "current" else None
    if rhr is not None and pd.notna(rhr):
        comp["rhr"] = _clip(100 - (float(rhr) - 40) * 2.5, 0, 100)
    elif w_state == "current":
        freshness["rhr"] = "missing"
        missing.append("rhr:missing_value")

    if (
        h is not None
        and h_state == "current"
        and pd.notna(h.get("last_night_avg_ms"))
        and pd.notna(h.get("weekly_avg_ms"))
        and h["weekly_avg_ms"] > 0
    ):
        ratio = h["last_night_avg_ms"] / h["weekly_avg_ms"]
        comp["hrv"] = _clip(50 + (ratio - 1) * 250, 0, 100)
    elif h_state == "current":
        freshness["hrv"] = "missing"
        missing.append("hrv:missing_value")

    sleep_value = None
    if w is not None and w_state == "current":
        if pd.notna(w.get("sleep_score")):
            sleep_value = float(w["sleep_score"])
        elif pd.notna(w.get("sleep_duration_s")):
            sleep_value = float(w["sleep_duration_s"]) / 3600 / 8 * 100
    if sleep_value is not None:
        comp["sleep"] = _clip(sleep_value, 0, 100)
    elif w_state == "current":
        freshness["sleep"] = "missing"
        missing.append("sleep:missing_value")

    if load_row is not None and load_state == "current" and pd.notna(load_row.get("atl")):
        comp["atl"] = _clip(100 - float(load_row["atl"]), 0, 100)
    elif load_state == "current":
        freshness["atl"] = "missing"
        missing.append("atl:missing_value")

    subjective: dict[str, float] = {}
    note, _note_date, note_state = latest_dated(daily_notes)
    if note is not None and note_state == "current":
        for key in ("mental_state", "fatigue", "stress", "soreness"):
            value = note.get(key)
            if value is not None and pd.notna(value):
                subjective[key] = float(value)

    active_events: list[dict[str, object]] = []
    if health_events is not None and not health_events.empty:
        for raw in health_events.to_dict(orient="records"):
            start = pd.to_datetime(raw.get("start_date"), errors="coerce")
            end = pd.to_datetime(raw.get("end_date"), errors="coerce")
            if pd.isna(start) or start.date() > as_of:
                continue
            if not pd.isna(end) and end.date() < as_of:
                continue
            event: dict[str, object] = {}
            for key, value in raw.items():
                if key in {"start_date", "end_date"}:
                    event[key] = None if pd.isna(value) else pd.Timestamp(value).date()
                elif pd.isna(value):
                    event[key] = None
                else:
                    event[key] = value
            active_events.append(event)
    active_events.sort(key=lambda event: str(event.get("id", "")))

    physiological = {"rhr", "hrv", "sleep"}.intersection(comp)
    if len(physiological) < 2:
        missing.append("physiological_minimum")
    available_weights = {
        k: float(v)
        for k, v in weights.items()
        if k in comp and math.isfinite(float(v)) and float(v) > 0
    }
    if not available_weights:
        missing.append("no_weighted_components")
    unique_missing = tuple(dict.fromkeys(missing))
    if len(physiological) < 2 or not available_weights:
        return RecoveryStatus(
            score=None,
            light="unknown",
            components=comp,
            source_dates=source_dates,
            freshness=freshness,
            missing_reasons=unique_missing,
            subjective=subjective,
            active_health_events=tuple(active_events),
        )

    weight_sum = sum(available_weights.values())
    score = sum(available_weights[k] * comp[k] for k in available_weights) / weight_sum
    if score >= C.RECOVERY_GREEN:
        light = "green"
    elif score >= C.RECOVERY_YELLOW:
        light = "yellow"
    else:
        light = "red"
    return RecoveryStatus(
        score=score,
        light=light,
        components=comp,
        source_dates=source_dates,
        freshness=freshness,
        missing_reasons=unique_missing,
        subjective=subjective,
        active_health_events=tuple(active_events),
    )


def sleep_debt(
    wellness: pd.DataFrame,
    need_s: float | None = None,
    window_days: int = C.SLEEP_DEBT_WINDOW_DAYS,
) -> pd.DataFrame:
    """Nightly sleep deficit vs personal need + rolling cumulative debt.

    Reads only sleep_duration_s (stage/score columns may be entirely NULL in
    some exports). `need_s` defaults to the athlete's own 90-day median night,
    clamped to [SLEEP_NEED_MIN_S, SLEEP_NEED_MAX_S] — self-calibrating instead
    of assuming a universal 8 h. Missing nights contribute 0 deficit (unknown
    is not debt). Negative debt = banked surplus within the window.
    Returns DataFrame[date, sleep_h, need_h, deficit_h, debt_h].
    """
    cols = ["date", "sleep_h", "need_h", "deficit_h", "debt_h"]
    if wellness.empty or "sleep_duration_s" not in wellness:
        return pd.DataFrame(columns=cols)
    s = (
        wellness[["date", "sleep_duration_s"]]
        .dropna()
        .drop_duplicates(subset=["date"])
        .set_index("date")["sleep_duration_s"]
        .sort_index()
        .astype("float64")
    )
    if s.empty:
        return pd.DataFrame(columns=cols)

    if need_s is None:
        last = pd.Timestamp(s.index.max())
        recent = s[pd.to_datetime(s.index) >= last - pd.Timedelta(days=90)]
        need_s = float(np.clip(recent.median(), C.SLEEP_NEED_MIN_S, C.SLEEP_NEED_MAX_S))

    idx = pd.to_datetime(s.index)
    full = pd.date_range(idx.min(), idx.max(), freq="D")
    nightly = pd.Series(s.to_numpy(), index=idx).reindex(full)
    deficit = (need_s - nightly) / 3600.0
    debt = deficit.fillna(0.0).rolling(window_days, min_periods=1).sum()
    return pd.DataFrame(
        {
            "date": full.date,
            "sleep_h": nightly.to_numpy() / 3600.0,
            "need_h": need_s / 3600.0,
            "deficit_h": deficit.to_numpy(),
            "debt_h": debt.to_numpy(),
        }
    )
