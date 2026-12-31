"""Pure daily plan-adherence record (prescribed vs actual + readiness band)."""
from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd


def compute_record(
    plan_workouts: list[dict],
    normalized_daily: pd.DataFrame,
    readiness_band: str,
    day: date,
) -> dict:
    """Build a plan_adherence row for `day` from the day's plan workout + actual normalized load."""
    pw = next(
        (w for w in plan_workouts if pd.to_datetime(w["date"]).date() == day),
        None,
    )
    actual = 0.0
    if normalized_daily is not None and not normalized_daily.empty:
        m = normalized_daily[
            pd.to_datetime(normalized_daily["date"]).dt.date == day
        ]
        actual = float(m["load"].sum())
    prescribed = (
        float(pw["target_load"])
        if pw and pw.get("target_load") is not None
        else 0.0
    )
    match: float | None = (
        min(actual / prescribed, 1.0) if prescribed > 0 else None
    )
    return {
        "plan_workout_id": pw["id"] if pw else None,
        "activity_id": None,
        "date": day.isoformat(),
        "prescribed_load": prescribed,
        "actual_load": actual,
        "match_score": match,
        "readiness_band": readiness_band,
    }


def session_completion(
    *,
    target_load: float | None,
    target_duration_s: float | None,
    actual_load: float | None,
    actual_duration_s: float | None,
) -> dict[str, Any]:
    """How much of ONE prescribed session was actually done.

    Deliberately different from `compute_record`, which answers "how did this day
    go against the plan" and caps its ratio at 1.0. A single adopted session is
    judged on its own, and the ratio is left uncapped: doing 140% of a prescribed
    easy run is a fact worth seeing, and capping it would make an overshoot look
    like perfect compliance.

    **Duration leads, and the reason is units.** The prescription's `target_load`
    is a TSS-style estimate from the workout library, while realized load is the
    normalized TRIMP-scaled blend — the same session measured on both scales
    reads 47 prescribed against 83 realized, so dividing one by the other makes
    every completed session look like a 1.8x overshoot. Minutes are minutes on
    both sides. It also matches what the scheduler actually prescribes: since
    ADR-0012 the week's driver is time, and load is the check.

    Load stands in only when the activity has no duration, and both ratios are
    returned either way. A load of zero is treated as no measurement rather than
    as a measured zero (ADR-0004): an activity with a duration has load, and a
    zero means the analysis has not produced one yet.
    """
    load_ratio = (
        float(actual_load) / float(target_load)
        if target_load
        and actual_load is not None
        and float(actual_load) > 0
        and float(target_load) > 0
        else None
    )
    duration_ratio = (
        float(actual_duration_s) / float(target_duration_s)
        if target_duration_s
        and actual_duration_s is not None
        and float(actual_duration_s) > 0
        and float(target_duration_s) > 0
        else None
    )
    if duration_ratio is not None:
        completion, basis, state = duration_ratio, "duration", "current"
    elif load_ratio is not None:
        completion, basis, state = load_ratio, "load", "current"
    else:
        completion, basis, state = None, None, "missing"
    return {
        "completion": completion,
        "basis": basis,
        "load_ratio": load_ratio,
        "duration_ratio": duration_ratio,
        "state": state,
        "reason": None if state == "current" else "no_comparable_actual",
    }
