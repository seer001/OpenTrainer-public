"""DFA-α1 for HRV — artifact correction, short-scale α1, rolling α1, HRVT detection.

Implements the non-invasive threshold method of Rogers et al. (2021, Front Physiol):
α1 crosses 0.75 at the aerobic threshold (HRVT1) and 0.5 at the anaerobic threshold
(HRVT2). Artifact correction follows the spirit of Lipponen & Tarvainen (2019).

Pure numpy; no I/O. Callers pass R-R in milliseconds.
"""

from __future__ import annotations

import numpy as np

_SCALE_MIN = 4
_SCALE_MAX = 16

EstimateValue = str | int | float | None


def correct_artifacts(
    rr_ms, win: int = 5, thresh: float = 0.2
) -> tuple[np.ndarray, float]:
    """Flag beats deviating >thresh from their local median and interpolate them.

    Returns (corrected_rr, artifact_pct). artifact_pct is the fraction of beats
    corrected — a quality signal (optical R-R runs high). NaN beats are treated
    as artifacts and interpolated away.

    Single-pass local median (in the spirit of Lipponen & Tarvainen 2019, not the
    full dual-threshold method). Known limitations, both surfaced via artifact_pct
    and the downstream quality gate rather than silently "fixed":
    - A run of more than ~2*win consecutive artifacts can dominate the local
      window and escape detection, so dense optical dropout is under-reported.
    - If fewer than 2 good beats remain, interpolation is skipped and the input is
      returned unmodified (artifact_pct still reflects the flagged fraction).
    The local (not global) median is deliberate: during a ramp the R-R baseline
    sweeps a wide range, and a global threshold would flag legitimate beats.
    """
    rr = np.asarray(rr_ms, dtype=float)
    n = rr.size
    if n < 3:
        return rr.copy(), 0.0
    bad = np.isnan(rr)
    for i in range(n):
        if bad[i]:
            continue
        lo, hi = max(0, i - win), min(n, i + win + 1)
        local = np.delete(rr[lo:hi], min(i - lo, hi - lo - 1))
        local = local[~np.isnan(local)]
        if local.size == 0:
            continue
        med = np.median(local)
        if med > 0 and abs(rr[i] - med) / med > thresh:
            bad[i] = True
    corrected = rr.copy()
    idx = np.arange(n)
    good = ~bad
    if bad.any() and good.sum() >= 2:
        corrected[bad] = np.interp(idx[bad], idx[good], rr[good])
    return corrected, float(bad.mean())


def dfa_alpha1(rr_ms, scale_min: int = _SCALE_MIN, scale_max: int = _SCALE_MAX) -> float | None:
    """Short-scale DFA α1 over box sizes [scale_min, scale_max] beats.

    Returns None if the series is too short (< 2*scale_max beats). Note: for
    uncorrelated data, short-scale α1 is biased upward (~0.6, not 0.5).
    """
    rr = np.asarray(rr_ms, dtype=float)
    n = rr.size
    if n < scale_max * 2:
        return None
    y = np.cumsum(rr - rr.mean())
    scales, fluct = [], []
    for s in range(scale_min, scale_max + 1):
        nb = n // s
        if nb < 1:
            continue
        ys = y[: nb * s].reshape(nb, s)
        t = np.arange(s)
        tt = t - t.mean()
        denom = (tt * tt).sum()
        slope = (ys * tt).sum(axis=1) / denom
        intercept = ys.mean(axis=1) - slope * t.mean()
        fit = slope[:, None] * t[None, :] + intercept[:, None]
        f = np.sqrt(((ys - fit) ** 2).mean())
        if f > 0:
            scales.append(s)
            fluct.append(f)
    if len(fluct) < 2:
        return None
    return float(np.polyfit(np.log(scales), np.log(fluct), 1)[0])


_MIN_BEATS = _SCALE_MAX * 2          # dfa_alpha1 needs >= 32 beats
_ARTIFACT_MAX = 0.05                 # Rogers/Gronwald quality bar


def rolling_alpha1(
    rr_ms, window_s: float = 120.0, step_s: float = 20.0
) -> list[tuple[float, float]]:
    """Sliding-window α1. Returns [(window_center_seconds, alpha1), ...].

    Beat times come from the cumulative R-R sum; each window holds the beats
    inside [center +/- window_s/2] and must have >= _MIN_BEATS beats.
    """
    rr = np.asarray(rr_ms, dtype=float)
    if rr.size < _MIN_BEATS:
        return []
    t = np.cumsum(rr) / 1000.0
    t = t - t[0]
    end = float(t[-1])
    out: list[tuple[float, float]] = []
    half = window_s / 2.0
    center = half
    while center <= end - half + 1e-9:
        seg = rr[(t >= center - half) & (t <= center + half)]
        if seg.size >= _MIN_BEATS:
            a = dfa_alpha1(seg)
            if a is not None:
                out.append((float(center), a))
        center += step_s
    return out


def detect_hrvt(alpha1, x, target: float) -> float | None:
    """Value of x where alpha1 crosses `target`, by linear interpolation.

    alpha1 and x are paired per-window arrays (x is HR or pace). Pairs with NaN
    are dropped; x is sorted ascending before scanning for a sign change.
    """
    a = np.asarray(alpha1, dtype=float)
    xx = np.asarray(x, dtype=float)
    mask = ~(np.isnan(a) | np.isnan(xx))
    a, xx = a[mask], xx[mask]
    if a.size < 2:
        return None
    order = np.argsort(xx)
    a, xx = a[order], xx[order]
    for i in range(a.size - 1):
        a0, a1 = a[i], a[i + 1]
        if a0 != a1 and (a0 - target) * (a1 - target) <= 0:
            frac = (a0 - target) / (a0 - a1)
            return float(xx[i] + frac * (xx[i + 1] - xx[i]))
    return None


def _interp_at(centers: np.ndarray, ts, vs) -> np.ndarray:
    """Interpolate vs(ts) at `centers`. `ts` must be monotonically non-decreasing
    (FIT record timestamps always are). Returns all-NaN if `ts` is empty."""
    ts = np.asarray(ts, dtype=float)
    vs = np.asarray(vs, dtype=float)
    if ts.size == 0:
        return np.full(centers.shape, np.nan)
    return np.interp(centers, ts, vs)


def compute_dfa_estimate(
    rr_ms,
    hr_time_s,
    hr_bpm,
    pace_time_s,
    pace_s_per_km,
    *,
    activity_id: int,
    sport: str = "running",
    artifact_max: float = _ARTIFACT_MAX,
    window_s: float = 120.0,
    step_s: float = 20.0,
) -> dict[str, EstimateValue]:
    """Full DFA-α1 estimate for one activity -> an `lt_estimates` row dict.

    HRVT1 (α1=0.75) and HRVT2 (α1=0.5) HR & pace are read off the α1-vs-intensity
    relationship. quality: 'insufficient' if too few beats / high artifact, 'low'
    if no threshold crossing found, else 'ok'.

    NOTE: the returned dict has date=None. `lt_estimates.date` is NOT NULL, so the
    caller MUST set row["date"] (from the activity's start_time) before persisting
    via replace_lt_estimate — this function cannot infer the date from R-R alone.
    """
    base: dict[str, EstimateValue] = {
        "date": None, "activity_id": activity_id, "method": "dfa_a1", "sport": sport,
        "lthr_bpm": None, "lt_speed_mps": None, "lt_pace_s_per_km": None, "lt_power_w": None,
        "hrvt1_bpm": None, "hrvt1_pace_s_per_km": None,
        "hrvt2_bpm": None, "hrvt2_pace_s_per_km": None,
        "alpha1_mean": None, "artifact_pct": None, "quality": "insufficient", "raw_json": None,
    }
    corrected, artifact_pct = correct_artifacts(rr_ms)
    base["artifact_pct"] = artifact_pct
    windows = rolling_alpha1(corrected, window_s=window_s, step_s=step_s)
    if not windows:
        return base
    centers = np.array([c for c, _ in windows])
    a1 = np.array([a for _, a in windows])
    base["alpha1_mean"] = float(a1.mean())
    if artifact_pct > artifact_max:
        base["quality"] = "insufficient"
        return base

    hr_at = _interp_at(centers, hr_time_s, hr_bpm)
    pace_at = _interp_at(centers, pace_time_s, pace_s_per_km)
    base["hrvt1_bpm"] = detect_hrvt(a1, hr_at, 0.75)
    base["hrvt2_bpm"] = detect_hrvt(a1, hr_at, 0.50)
    base["hrvt1_pace_s_per_km"] = detect_hrvt(a1, pace_at, 0.75)
    base["hrvt2_pace_s_per_km"] = detect_hrvt(a1, pace_at, 0.50)
    found = any(base[k] is not None for k in ("hrvt1_bpm", "hrvt2_bpm"))
    base["quality"] = "ok" if found else "low"
    return base
