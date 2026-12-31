"""Pure fitness analytics extracted from the compatibility metrics facade."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

from opentrainer.analysis import constants as C

RUNNING_FORM_COLUMNS: tuple[str, ...] = (
    "avg_cadence_spm",
    "avg_stride_length_m",
    "avg_vertical_oscillation_cm",
    "avg_vertical_ratio_pct",
    "avg_ground_contact_time_ms",
    "avg_gct_balance_pct",
    "avg_running_power_w",
    "grade_adjusted_pace_s_per_km",
)


def aerobic_efficiency(runs: pd.DataFrame) -> pd.DataFrame:
    """Aerobic efficiency = speed (m/s) / avg_hr, per run.

    `runs` needs: activity_id, local_date, distance_m, duration_s, avg_hr.
    Drops rows with non-positive distance/duration/HR.
    Returns DataFrame[local_date, activity_id, speed_m_per_s, avg_hr, ef].
    """
    if runs.empty:
        return pd.DataFrame(columns=["local_date", "activity_id", "speed_m_per_s", "avg_hr", "ef"])
    df = runs.copy()
    mask = (df["distance_m"] > 0) & (df["duration_s"] > 0) & (df["avg_hr"] > 0)
    df = df.loc[mask].copy()
    df["speed_m_per_s"] = df["distance_m"] / df["duration_s"]
    df["ef"] = df["speed_m_per_s"] / df["avg_hr"]
    return df[["local_date", "activity_id", "speed_m_per_s", "avg_hr", "ef"]].reset_index(drop=True)


@dataclass(frozen=True)
class RiegelPrediction:
    from_key: str
    target_key: str
    predicted_s: float


def riegel_predict(
    pb_seconds: dict[str, float],
    targets: tuple[str, ...] = ("5k", "10k", "HM", "M"),
    exponent: float = C.RIEGEL_EXPONENT,
) -> list[RiegelPrediction]:
    """Predict race times via ``T2 = T1 * (D2/D1)^exponent``.

    Each target uses the PB nearest in log-distance as the basis.
    Returns [] when there are no PBs.
    """
    if not pb_seconds:
        return []
    preds: list[RiegelPrediction] = []
    for tkey in targets:
        td = C.DISTANCE_BY_KEY.get(tkey)
        if td is None:
            continue
        basis = min(
            pb_seconds,
            key=lambda k: (
                abs(math.log(td.meters / C.DISTANCE_BY_KEY[k].meters))
                if k in C.DISTANCE_BY_KEY
                else math.inf
            ),
        )
        bd = C.DISTANCE_BY_KEY[basis]
        t2 = pb_seconds[basis] * (td.meters / bd.meters) ** exponent
        preds.append(RiegelPrediction(from_key=basis, target_key=tkey, predicted_s=t2))
    return preds


def pbs_by_distance(
    runs: pd.DataFrame,
    distances: tuple[C.RaceDistance, ...] = C.STANDARD_DISTANCES,
) -> pd.DataFrame:
    """Best (fastest) duration per distance bucket, all-time.

    A run counts toward a bucket if its distance is within the bucket's
    tolerance. Returns DataFrame[distance_key, label, meters, best_duration_s,
    achieved_on, activity_id].
    """
    cols = ["distance_key", "label", "meters", "best_duration_s", "achieved_on", "activity_id"]
    if runs.empty:
        return pd.DataFrame(columns=cols)
    rows = []
    for d in distances:
        lo = d.meters * (1 - d.tolerance_pct / 100)
        hi = d.meters * (1 + d.tolerance_pct / 100)
        cand = runs[
            (runs["distance_m"] >= lo) & (runs["distance_m"] <= hi) & (runs["duration_s"] > 0)
        ]
        if cand.empty:
            continue
        best = cand.loc[cand["duration_s"].idxmin()]
        rows.append(
            {
                "distance_key": d.key,
                "label": d.label,
                "meters": d.meters,
                "best_duration_s": float(best["duration_s"]),
                "achieved_on": best["local_date"],
                "activity_id": best["activity_id"],
            }
        )
    return pd.DataFrame(rows, columns=cols)


def pb_progression(runs: pd.DataFrame, distance_key: str) -> pd.DataFrame:
    """Chronological efforts in one bucket with cumulative-min PB flags.

    Returns DataFrame[local_date, duration_s, is_new_pb].
    """
    cols = ["local_date", "duration_s", "is_new_pb"]
    d = C.DISTANCE_BY_KEY.get(distance_key)
    if d is None or runs.empty:
        return pd.DataFrame(columns=cols)
    lo = d.meters * (1 - d.tolerance_pct / 100)
    hi = d.meters * (1 + d.tolerance_pct / 100)
    cand = runs[
        (runs["distance_m"] >= lo) & (runs["distance_m"] <= hi) & (runs["duration_s"] > 0)
    ].sort_values("local_date")
    if cand.empty:
        return pd.DataFrame(columns=cols)
    dur = cand["duration_s"].astype("float64").reset_index(drop=True)
    cm = dur.cummin()
    is_new = cm.diff().lt(0)
    is_new.iloc[0] = True
    return pd.DataFrame(
        {"local_date": cand["local_date"].to_numpy(), "duration_s": dur, "is_new_pb": is_new}
    )


def daniels_vo2(v_m_per_min: float) -> float:
    """O2 cost of running at velocity v (m/min): A + B*v + C*v^2."""
    return C.DANIELS_A + C.DANIELS_B * v_m_per_min + C.DANIELS_C * v_m_per_min**2


def daniels_pct_max(t_min: float) -> float:
    """Fraction of VO2max sustainable for a race of duration t (minutes)."""
    return (
        C.DANIELS_PCT_BASE
        + C.DANIELS_PCT_P1 * math.exp(C.DANIELS_PCT_D1 * t_min)
        + C.DANIELS_PCT_P2 * math.exp(C.DANIELS_PCT_D2 * t_min)
    )


def _velocity_for_vo2(vo2: float) -> float:
    """Inverse of daniels_vo2: solve C*v^2 + B*v + (A - vo2) = 0 for v>0."""
    a, b, c = C.DANIELS_C, C.DANIELS_B, C.DANIELS_A - vo2
    disc = b * b - 4 * a * c
    if disc < 0:
        return float("nan")
    return (-b + math.sqrt(disc)) / (2 * a)


def effective_vo2max(
    runs: pd.DataFrame,
    max_hr: float,
    rest_hr_by_date: pd.Series,
    correction_factor: float = 1.0,
    pct_model: str = "hrr",
    gap_col: str | None = None,
    include_col: str | None = "include_in_vo2max",
) -> pd.DataFrame:
    """Per-run effective VO2max from avg pace + avg HR.

    VO2 at avg velocity (Daniels) divided by the %VO2max implied by heart-rate
    reserve, times an athlete correction factor. Drops rows missing pace/HR.
    When ``include_col`` is present, rows whose local annotation is zero are
    also omitted; a missing column keeps legacy callers fully included.
    With `gap_col`, rows carrying a positive grade-adjusted pace use it for
    velocity; trail rows WITHOUT one are dropped — raw trail pace is not
    road-comparable and would drag the estimate down.
    Returns DataFrame[activity_id, local_date, vo2, pct_vo2max, vo2max].
    """
    cols = ["activity_id", "local_date", "vo2", "pct_vo2max", "vo2max"]
    if runs.empty:
        return pd.DataFrame(columns=cols)
    df = runs.copy()
    rest = df["local_date"].map(rest_hr_by_date)
    mask = (
        (df["distance_m"] > 0)
        & (df["duration_s"] > 0)
        & (df["avg_hr"] > 0)
        & rest.notna()
        & (max_hr > rest)
    )
    if include_col is not None and include_col in df:
        included = pd.to_numeric(df[include_col], errors="coerce").fillna(1).eq(1)
        mask &= included
    use_gap = gap_col is not None and gap_col in df
    if use_gap:
        has_gap = df[gap_col].notna() & (df[gap_col] > 0)
        if "sport" in df:
            mask &= has_gap | ~df["sport"].isin(C.TRAIL_SPORTS)
    df = df.loc[mask].copy()
    rest = rest.loc[df.index]
    if df.empty:
        return pd.DataFrame(columns=cols)
    v = df["distance_m"] / (df["duration_s"] / 60.0)
    if use_gap:
        gap = df[gap_col]
        v = v.mask(gap.notna() & (gap > 0), 60_000.0 / gap)
    vo2 = C.DANIELS_A + C.DANIELS_B * v + C.DANIELS_C * v**2
    hrr = (df["avg_hr"] - rest) / (max_hr - rest)
    if pct_model == "hrr":
        pct = hrr.clip(C.VO2MAX_PCT_MIN, 1.0)
    else:
        raise ValueError(f"unknown pct_model: {pct_model}")
    vo2max = (vo2 / pct) * correction_factor
    return pd.DataFrame(
        {
            "activity_id": df["activity_id"].to_numpy(),
            "local_date": df["local_date"].to_numpy(),
            "vo2": vo2.to_numpy(),
            "pct_vo2max": pct.to_numpy(),
            "vo2max": vo2max.to_numpy(),
        }
    )


@dataclass(frozen=True)
class EffectiveVo2maxShape:
    """Versioned 30-day effective VO₂max aggregate.

    ``estimate`` is the latest eligible per-activity estimate in the window;
    ``shape`` is the arithmetic mean of all eligible estimates. ``None`` means
    unknown/expired, never a fabricated neutral value.
    """

    estimate: float | None
    shape: float | None
    sample_count: int
    range_start: date | None
    range_end: date | None
    correction_factor: float
    freshness: str  # "current" | "stale" | "unknown"
    freshness_days: int | None
    reason: str | None
    excluded_activity_ids: tuple[int, ...] = ()
    algorithm_version: str = C.VO2_SHAPE_ALGORITHM_VERSION

    @property
    def date_range(self) -> tuple[date | None, date | None]:
        """Inclusive range of eligible activity dates."""
        return self.range_start, self.range_end

    @property
    def range(self) -> tuple[date | None, date | None]:
        """Short alias for serializers/UI code that calls this a date range."""
        return self.date_range


def _empty_vo2max_shape(
    correction_factor: float,
    *,
    freshness: str,
    freshness_days: int | None,
    reason: str,
    excluded_activity_ids: tuple[int, ...] = (),
) -> EffectiveVo2maxShape:
    return EffectiveVo2maxShape(
        estimate=None,
        shape=None,
        sample_count=0,
        range_start=None,
        range_end=None,
        correction_factor=correction_factor,
        freshness=freshness,
        freshness_days=freshness_days,
        reason=reason,
        excluded_activity_ids=excluded_activity_ids,
    )


def effective_vo2max_shape(
    runs: pd.DataFrame,
    max_hr: float,
    rest_hr_by_date: pd.Series,
    *,
    as_of: date | None = None,
    window_days: int = 30,
    correction_factor: float = 1.0,
    pct_model: str = "hrr",
    gap_col: str | None = None,
) -> EffectiveVo2maxShape:
    """Calculate v2 Effective VO₂max shape over an inclusive date window.

    Each eligible activity uses the public HRR + pace/GAP estimate. Shape is
    the arithmetic mean, while the latest activity's estimate is exposed as
    ``estimate`` for UI drill-down. The rolling maximum remains explicitly
    available as :func:`legacy_vo2max_trend`.
    """
    if window_days <= 0:
        raise ValueError("window_days must be positive")
    if not math.isfinite(float(correction_factor)) or correction_factor <= 0:
        raise ValueError("correction_factor must be finite and positive")
    factor = float(correction_factor)
    if runs.empty or "local_date" not in runs:
        return _empty_vo2max_shape(
            factor,
            freshness="unknown",
            freshness_days=None,
            reason="no_eligible_activities",
        )

    source_dates = pd.to_datetime(runs["local_date"], errors="coerce").dt.date
    valid_source = source_dates.notna()
    if not valid_source.any():
        return _empty_vo2max_shape(
            factor,
            freshness="unknown",
            freshness_days=None,
            reason="no_eligible_activities",
        )
    resolved_as_of = as_of or max(source_dates[valid_source])
    window_start = resolved_as_of - timedelta(days=window_days - 1)
    in_window = valid_source & source_dates.le(resolved_as_of) & source_dates.ge(window_start)
    window_source = runs.loc[in_window]
    source_ids = (
        tuple(sorted(int(value) for value in window_source["activity_id"].dropna().tolist()))
        if "activity_id" in window_source
        else ()
    )

    estimates = effective_vo2max(
        runs,
        max_hr=max_hr,
        rest_hr_by_date=rest_hr_by_date,
        correction_factor=factor,
        pct_model=pct_model,
        gap_col=gap_col,
    )
    if estimates.empty:
        eligible = estimates
    else:
        estimate_dates = pd.to_datetime(estimates["local_date"], errors="coerce").dt.date
        estimate_in_window = (
            estimate_dates.notna()
            & estimate_dates.le(resolved_as_of)
            & estimate_dates.ge(window_start)
        )
        eligible = estimates.loc[estimate_in_window].copy()

    eligible_ids = (
        set(int(value) for value in eligible["activity_id"].dropna().tolist())
        if not eligible.empty and "activity_id" in eligible
        else set()
    )
    excluded_ids = tuple(sorted(set(source_ids) - eligible_ids))

    if eligible.empty:
        historical = estimates.copy()
        if not historical.empty:
            historical_dates = pd.to_datetime(historical["local_date"], errors="coerce").dt.date
            historical = historical.loc[
                historical_dates.notna() & historical_dates.le(resolved_as_of)
            ]
        if historical.empty:
            return _empty_vo2max_shape(
                factor,
                freshness="unknown",
                freshness_days=None,
                reason="no_eligible_activities",
                excluded_activity_ids=excluded_ids,
            )
        last_date = max(pd.to_datetime(historical["local_date"]).dt.date)
        return _empty_vo2max_shape(
            factor,
            freshness="stale",
            freshness_days=(resolved_as_of - last_date).days,
            reason="expired_window",
            excluded_activity_ids=excluded_ids,
        )

    eligible_dates = pd.to_datetime(eligible["local_date"], errors="coerce").dt.date
    values = pd.to_numeric(eligible["vo2max"], errors="coerce").dropna()
    if values.empty:
        return _empty_vo2max_shape(
            factor,
            freshness="unknown",
            freshness_days=None,
            reason="no_eligible_activities",
            excluded_activity_ids=excluded_ids,
        )
    latest_index = eligible_dates.loc[values.index].idxmax()
    latest_date = eligible_dates.loc[latest_index]
    return EffectiveVo2maxShape(
        estimate=float(eligible.loc[latest_index, "vo2max"]),
        shape=float(values.mean()),
        sample_count=int(values.size),
        range_start=min(eligible_dates.loc[values.index]),
        range_end=max(eligible_dates.loc[values.index]),
        correction_factor=factor,
        freshness="current",
        freshness_days=(resolved_as_of - latest_date).days,
        reason=None,
        excluded_activity_ids=excluded_ids,
    )


def legacy_vo2max_trend(
    vo2max_per_run: pd.DataFrame,
    window_days: int = 30,
    as_of: date | None = None,
) -> pd.Series:
    """Legacy ``window_days`` rolling MAX of per-run effective VO₂max."""
    if vo2max_per_run.empty:
        return pd.Series(dtype="float64")
    daily = vo2max_per_run.groupby("local_date")["vo2max"].max()
    daily.index = pd.to_datetime(daily.index)
    end = pd.Timestamp(as_of) if as_of is not None else daily.index.max()
    if end < daily.index.min():
        return pd.Series(dtype="float64")
    full = pd.date_range(daily.index.min(), end, freq="D")
    daily = daily.reindex(full)
    return daily.rolling(window_days, min_periods=1).max()


def vo2max_trend(
    vo2max_per_run: pd.DataFrame,
    window_days: int = 30,
    as_of: date | None = None,
) -> pd.Series:
    """Compatibility alias for the explicitly legacy rolling-max helper."""
    return legacy_vo2max_trend(vo2max_per_run, window_days=window_days, as_of=as_of)


def vdot_from_race(distance_m: float, duration_s: float) -> float:
    """VDOT (effective VO2max) implied by a single race performance."""
    v = distance_m / (duration_s / 60.0)
    return daniels_vo2(v) / daniels_pct_max(duration_s / 60.0)


def vdot_from_vo2max(vo2max: float) -> float:
    """Daniels treats VDOT and effective VO2max as equivalent."""
    return vo2max


def calibrate_correction_factor(race_vdot: float | None, uncorrected_vo2max: float | None) -> float:
    """Scale so the best race's effective VO2max matches its VDOT. 1.0 if unknown."""
    if not race_vdot or not uncorrected_vo2max:
        return 1.0
    return race_vdot / uncorrected_vo2max


def daniels_paces(vdot: float) -> dict[str, float]:
    """Training paces (s/km) per zone E/M/T/I/R from VDOT."""
    out: dict[str, float] = {}
    for zone, pct in C.DANIELS_ZONE_PCT.items():
        v = _velocity_for_vo2(pct * vdot)  # m/min
        out[zone] = 60000.0 / v if v and v > 0 else float("nan")
    return out


def _predict_time_vdot(vdot: float, distance_m: float) -> float:
    """Race time (s) for a distance at a given VDOT, via bisection on duration."""

    def f(t_min: float) -> float:
        v = distance_m / t_min
        return daniels_vo2(v) - vdot * daniels_pct_max(t_min)

    lo, hi = 0.5, 1000.0
    flo, fhi = f(lo), f(hi)
    if flo == 0:
        return lo * 60
    if flo * fhi > 0:  # no sign change → fall back to Riegel-ish, shouldn't happen
        return float("nan")
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = f(mid)
        if fm == 0:
            break
        if flo * fm < 0:
            hi, fhi = mid, fm
        else:
            lo, flo = mid, fm
    return ((lo + hi) / 2) * 60


@dataclass(frozen=True)
class RacePrediction:
    model: str  # "riegel" | "vdot" | "cameron"
    target_key: str
    predicted_s: float


def _nearest_basis(pb_seconds: dict[str, float], target_m: float) -> str | None:
    cands = [k for k in pb_seconds if k in C.DISTANCE_BY_KEY]
    if not cands:
        return None
    return min(cands, key=lambda k: abs(math.log(target_m / C.DISTANCE_BY_KEY[k].meters)))


def _cameron_a(d_m: float) -> float:
    return float(C.CAMERON_A + C.CAMERON_B * d_m + C.CAMERON_C * d_m**C.CAMERON_E)


def race_predict_models(
    pb_seconds: dict[str, float],
    vdot: float | None = None,
    targets: tuple[str, ...] = ("5k", "10k", "HM", "M"),
) -> list[RacePrediction]:
    """Riegel + VDOT + Cameron predictions per target distance.

    Riegel/Cameron use the nearest-distance PB as basis. VDOT uses `vdot` if
    given, else derived from the best (highest-VDOT) available PB.
    """
    if not pb_seconds:
        return []
    if vdot is None:
        vdot = max(
            vdot_from_race(C.DISTANCE_BY_KEY[k].meters, t)
            for k, t in pb_seconds.items()
            if k in C.DISTANCE_BY_KEY
        )
    preds: list[RacePrediction] = []
    for tkey in targets:
        td = C.DISTANCE_BY_KEY.get(tkey)
        if td is None:
            continue
        basis = _nearest_basis(pb_seconds, td.meters)
        if basis is not None:
            bd = C.DISTANCE_BY_KEY[basis]
            riegel_s = pb_seconds[basis] * (td.meters / bd.meters) ** C.RIEGEL_EXPONENT
            cameron_s = (
                (pb_seconds[basis] / bd.meters)
                * (_cameron_a(bd.meters) / _cameron_a(td.meters))
                * td.meters
            )
            preds.append(RacePrediction("riegel", tkey, riegel_s))
            preds.append(RacePrediction("cameron", tkey, cameron_s))
        preds.append(RacePrediction("vdot", tkey, _predict_time_vdot(vdot, td.meters)))
    return preds


def basic_endurance(distance_km: float, exponent: float = C.BASIC_ENDURANCE_EXP) -> float:
    """% marathon-shape required for a distance: distance_km ** exponent."""
    return float(distance_km**exponent)


@dataclass(frozen=True)
class MarathonShape:
    shape_pct: float
    mileage_component: float
    long_run_component: float
    weekly_mileage_km: float = 0.0
    long_run_completion: float = 0.0
    target_distance_km: float = C.MARATHON_TARGET_DISTANCE_KM
    mileage_weight: float = C.MARATHON_MILEAGE_WEIGHT
    mileage_window_weeks: int = C.MARATHON_SHAPE_WEEKS
    long_run_window_weeks: int = C.MARATHON_LONG_RUN_WEEKS
    long_run_count: int = 0
    freshness: str = "unknown"  # "current" | "stale" | "unknown" | "legacy"
    freshness_days: int | None = None
    reason: str | None = None
    algorithm_version: str = C.MARATHON_SHAPE_ALGORITHM_VERSION


def marathon_shape(
    runs: pd.DataFrame,
    today: date,
    weeks: int | None = None,
    *,
    mileage_window_weeks: int = C.MARATHON_SHAPE_WEEKS,
    long_run_window_weeks: int = C.MARATHON_LONG_RUN_WEEKS,
    mileage_weight: float = C.MARATHON_MILEAGE_WEIGHT,
    target_distance_km: float = C.MARATHON_TARGET_DISTANCE_KM,
) -> MarathonShape:
    """Transparent v2 endurance proxy with independent volume and long-run windows.

    The optional ``weeks`` argument is retained as a compatibility escape hatch
    for callers of the former single-window helper; new callers should use the
    explicit bounded settings below. The v2 long-run component averages capped
    completion fractions across qualifying long runs instead of selecting one
    maximum activity.
    """
    if weeks is not None:
        return legacy_marathon_shape(runs, today, weeks=weeks)
    if not 4 <= mileage_window_weeks <= 52:
        raise ValueError("mileage_window_weeks must be between 4 and 52")
    if not 1 <= long_run_window_weeks <= mileage_window_weeks:
        raise ValueError("long_run_window_weeks must fit within mileage_window_weeks")
    if not math.isfinite(float(mileage_weight)) or not 0.0 <= mileage_weight <= 1.0:
        raise ValueError("mileage_weight must be between 0 and 1")
    if not math.isfinite(float(target_distance_km)) or not 1.0 <= target_distance_km <= 100.0:
        raise ValueError("target_distance_km must be between 1 and 100 km")

    factor = float(mileage_weight)
    target = float(target_distance_km)

    def empty_result(
        freshness: str,
        reason: str,
        freshness_days: int | None = None,
    ) -> MarathonShape:
        return MarathonShape(
            shape_pct=0.0,
            mileage_component=0.0,
            long_run_component=0.0,
            weekly_mileage_km=0.0,
            long_run_completion=0.0,
            target_distance_km=target,
            mileage_weight=factor,
            mileage_window_weeks=mileage_window_weeks,
            long_run_window_weeks=long_run_window_weeks,
            long_run_count=0,
            freshness=freshness,
            freshness_days=freshness_days,
            reason=reason,
        )

    if runs.empty or not {"local_date", "distance_m"}.issubset(runs.columns):
        return empty_result("unknown", "no_eligible_activities")

    dates = pd.to_datetime(runs["local_date"], errors="coerce").dt.date
    distances = pd.to_numeric(runs["distance_m"], errors="coerce") / 1000.0
    valid = dates.notna() & distances.notna() & distances.gt(0) & dates.le(today)
    if not valid.any():
        return empty_result("unknown", "no_eligible_activities")
    mileage_start = today - timedelta(weeks=mileage_window_weeks)
    long_run_start = today - timedelta(weeks=long_run_window_weeks)
    mileage_mask = valid & dates.ge(mileage_start)
    mileage_distances = distances.loc[mileage_mask]
    if mileage_distances.empty:
        last_date = max(dates.loc[valid])
        return empty_result("stale", "stale_window", (today - last_date).days)

    weekly_mileage = float(mileage_distances.sum() / mileage_window_weeks)
    mileage_component = basic_endurance(weekly_mileage) if weekly_mileage > 0 else 0.0
    long_mask = mileage_mask & dates.ge(long_run_start)
    long_distances = distances.loc[long_mask]
    qualifying = long_distances[long_distances >= target * C.MARATHON_LONG_RUN_QUALIFY_FRACTION]
    long_target = target * C.MARATHON_LONG_RUN_TARGET_FRACTION
    completions = (qualifying / long_target).clip(upper=1.0)
    long_completion = float(completions.mean()) if not completions.empty else 0.0
    long_component = basic_endurance(target) * long_completion
    shape = factor * mileage_component + (1.0 - factor) * long_component
    latest_date = max(dates.loc[mileage_mask])
    return MarathonShape(
        shape_pct=float(shape),
        mileage_component=float(mileage_component),
        long_run_component=float(long_component),
        weekly_mileage_km=weekly_mileage,
        long_run_completion=long_completion,
        target_distance_km=target,
        mileage_weight=factor,
        mileage_window_weeks=mileage_window_weeks,
        long_run_window_weeks=long_run_window_weeks,
        long_run_count=int(completions.size),
        freshness="current",
        freshness_days=(today - latest_date).days,
        reason=None,
    )


def legacy_marathon_shape(
    runs: pd.DataFrame, today: date, weeks: int = C.MARATHON_SHAPE_WEEKS
) -> MarathonShape:
    """Legacy single-window proxy retained for Phase 0 golden comparison."""
    if runs.empty:
        return MarathonShape(
            0.0,
            0.0,
            0.0,
            freshness="legacy",
            reason="no_eligible_activities",
            algorithm_version="legacy",
        )
    start = today - timedelta(weeks=weeks)
    dates = pd.to_datetime(runs["local_date"], errors="coerce").dt.date
    w = runs[dates.ge(start) & dates.le(today)]
    if w.empty:
        return MarathonShape(
            0.0, 0.0, 0.0, freshness="legacy", reason="stale_window", algorithm_version="legacy"
        )
    avg_weekly_km = (w["distance_m"].sum() / 1000.0) / weeks
    long_run_km = w["distance_m"].max() / 1000.0
    mile = basic_endurance(avg_weekly_km) if avg_weekly_km > 0 else 0.0
    longc = basic_endurance(long_run_km) if long_run_km > 0 else 0.0
    shape = (2 / 3) * mile + (1 / 3) * longc
    return MarathonShape(
        shape_pct=shape,
        mileage_component=mile,
        long_run_component=longc,
        weekly_mileage_km=avg_weekly_km,
        target_distance_km=C.MARATHON_TARGET_DISTANCE_KM,
        mileage_weight=2 / 3,
        mileage_window_weeks=weeks,
        long_run_window_weeks=weeks,
        long_run_count=1,
        freshness="legacy",
        reason=None,
        algorithm_version="legacy",
    )


def calculated_running_power(
    runs: pd.DataFrame,
    weight_by_date: pd.Series,
    energy_cost: float = C.RUN_ENERGY_COST,
) -> pd.DataFrame:
    """GOVSS-ish average running power (W). NaN where no body weight is logged.

    P = energy_cost·m·v + m·g·grade·v  (v = avg speed m/s, grade = elev_gain/dist).
    """
    cols = ["activity_id", "calc_power_w"]
    if runs.empty:
        return pd.DataFrame(columns=cols)
    df = runs.copy()
    m = df["local_date"].map(weight_by_date).astype("float64")
    v = df["distance_m"] / df["duration_s"]
    grade = df.get("elevation_gain_m", pd.Series(0.0, index=df.index)).fillna(0) / df[
        "distance_m"
    ].replace(0, np.nan)
    power = energy_cost * m * v + m * 9.81 * grade * v
    valid = m.notna() & (df["duration_s"] > 0) & (df["distance_m"] > 0)
    power = power.where(valid)
    return pd.DataFrame(
        {"activity_id": df["activity_id"].to_numpy(), "calc_power_w": power.to_numpy()}
    )


_MMP_DURATIONS: tuple[int, ...] = (180, 300, 480, 720, 1200, 3600)


_CP_DURATIONS: tuple[int, ...] = (180, 300, 480, 720)  # 3-12 min, the CP "severe" band


_FTP_WINDOW_S = 1200  # 20 min


def mean_max_power(
    power: Iterable[float],
    durations: tuple[int, ...] = _MMP_DURATIONS,
) -> dict[int, float]:
    """Best rolling-average power (W) for each window in `durations`.

    The mean-maximal-power (MMP) curve for one ride. `power` is the per-second
    watt stream; NaN gaps count as 0 W (a gap lowers, never inflates, an
    average). Windows longer than the ride are omitted from the result.
    """
    p = np.nan_to_num(np.asarray(power, dtype="float64"), nan=0.0)
    n = len(p)
    if n == 0:
        return {}
    csum = np.concatenate(([0.0], np.cumsum(p)))
    out: dict[int, float] = {}
    for d in durations:
        if d <= 0 or d > n:
            continue
        windows = (csum[d:] - csum[:-d]) / d
        out[int(d)] = float(windows.max())
    return out


def normalized_power(power: Iterable[float], window_s: int = 30) -> float | None:
    """Coggan Normalized Power (W): (mean of 30 s-rolling-mean^4)^0.25.

    None when the ride has fewer than `window_s` samples (NP undefined).
    """
    s = pd.Series(power, dtype="float64")
    if int(s.notna().sum()) < window_s:
        return None
    roll = s.rolling(window_s, min_periods=window_s).mean().dropna()
    if roll.empty:
        return None
    return float(roll.pow(4).mean() ** 0.25)


def ftp_from_ride(mmp: dict[int, float], ride_seconds: int) -> tuple[float | None, str, str]:
    """Estimate one ride's FTP-proxy (W) from its MMP curve. Hybrid + quality.

    Returns ``(ftp_w, quality, method_note)``:
    - A near-maximal 20-min effort (best-20min ≥ 0.85× best-5min, i.e. sustained
      rather than a short spike) → Coggan/Friel ``best_20min × 0.95``, ``"ok"``.
    - Else fit the 2-parameter Critical Power model on the 3-12 min maxima
      (work ``P·t`` is linear in ``t`` with slope = CP ≈ FTP) → ``"low"``.
    - Else not enough sustained data → ``(None, "insufficient", …)``.
    """
    p20 = mmp.get(_FTP_WINDOW_S)
    p5 = mmp.get(300)
    if p20 is not None and (p5 is None or p20 >= 0.85 * p5):
        return round(p20 * 0.95, 1), "ok", "20min_x0.95"
    pts = [(d, mmp[d]) for d in _CP_DURATIONS if d in mmp]
    if len(pts) >= 2:
        t = np.array([d for d, _ in pts], dtype="float64")
        work = np.array([p * d for d, p in pts], dtype="float64")  # work = P·t
        cp = float(np.polyfit(t, work, 1)[0])  # slope = critical power
        if cp > 0:
            return round(cp, 1), "low", "cp_model"
    return None, "insufficient", "insufficient"


CYCLING_LTHR_OFFSET = 5


def ftp_at_lthr(
    samples: pd.DataFrame,
    lthr: float,
    *,
    hr_lo_span: float = 20.0,
    hr_hi_span: float = 10.0,
    min_samples: int = 500,
    min_bin: int = 50,
) -> tuple[float | None, int, str]:
    """FTP (W) = sustained power at the lactate-threshold HR.

    The athlete rarely rides maximally, so a max-effort method just measures easy
    riding. Instead model the power↔HR relationship and read the power at `lthr` —
    the power-at-lactate-threshold definition of FTP.

    Power↔HR is flat at easy HR and only tracks linearly near threshold, and easy
    samples vastly outnumber hard ones — so a whole-range fit underestimates. We
    fit only the near-threshold band ``[lthr − hr_lo_span, lthr + hr_hi_span]``:
    per-second `samples` (cols `hr`, `power_w`) are binned by HR (5 bpm) to median
    power, then an (unweighted) linear fit of median power on mean HR is evaluated
    at `lthr`. Returns ``(ftp_w, n_samples, quality)`` — `quality` is ``"ok"`` when
    `lthr` lies inside the fitted HR span (interpolation), ``"low"`` when
    extrapolating, ``"insufficient"`` when there is too little data.
    """
    df = samples.dropna(subset=["hr", "power_w"])
    df = df[(df["hr"] > 0) & (df["power_w"] > 0)]
    if len(df) < min_samples:
        return None, len(df), "insufficient"
    band = df[(df["hr"] >= lthr - hr_lo_span) & (df["hr"] <= lthr + hr_hi_span)]
    binned = (
        band.assign(bin=(band["hr"] // 5 * 5))
        .groupby("bin")
        .agg(n=("power_w", "size"), hr=("hr", "mean"), med=("power_w", "median"))
    )
    binned = binned[binned["n"] >= min_bin]
    if len(binned) < 3:
        return None, int(len(band)), "insufficient"
    slope, intercept = np.polyfit(binned["hr"], binned["med"], 1)
    ftp = float(slope * lthr + intercept)
    if ftp <= 0:
        return None, int(len(band)), "insufficient"
    quality = "ok" if binned["hr"].min() <= lthr <= binned["hr"].max() else "low"
    return round(ftp, 1), int(len(band)), quality


def cycling_ftp_trend(per_ride: pd.DataFrame, window_days: int = 42) -> pd.Series:
    """`window_days`-rolling MAX of per-ride FTP-proxies = "current FTP".

    Mirrors `vo2max_trend`: the best recent ride defines current fitness. Input
    is `lt_estimates`-shaped (columns `date`, `lt_power_w`); returns a daily
    Series indexed by date.
    """
    if per_ride.empty:
        return pd.Series(dtype="float64")
    daily = per_ride.dropna(subset=["lt_power_w"]).groupby("date")["lt_power_w"].max()
    if daily.empty:
        return pd.Series(dtype="float64")
    daily.index = pd.to_datetime(daily.index)
    full = pd.date_range(daily.index.min(), daily.index.max(), freq="D")
    daily = daily.reindex(full)
    return daily.rolling(window_days, min_periods=1).max()


def running_form_trends(
    runs: pd.DataFrame,
    *,
    rolling_window: int = 10,
) -> pd.DataFrame:
    """Return stored running-dynamics values plus last-N valid-value means.

    Garmin owns the activity-summary values.  Analysis Core only performs the
    same smoothing used by the legacy Running Form page: each metric is rolled
    independently over its last ``rolling_window`` non-null observations.  A
    missing metric stays missing and is never converted to zero.
    """
    if rolling_window < 1:
        raise ValueError("rolling_window must be positive")
    identity = ["activity_id", "local_date", "sport"]
    output_columns = [
        *identity,
        *RUNNING_FORM_COLUMNS,
        *(f"{column}_rolling" for column in RUNNING_FORM_COLUMNS),
    ]
    if runs.empty:
        return pd.DataFrame(columns=output_columns)

    frame = runs.copy()
    for column in identity:
        if column not in frame:
            frame[column] = None
    for column in RUNNING_FORM_COLUMNS:
        if column not in frame:
            frame[column] = np.nan
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.sort_values(["local_date", "activity_id"]).reset_index(drop=True)
    for column in RUNNING_FORM_COLUMNS:
        valid = frame[column].dropna()
        frame[f"{column}_rolling"] = valid.rolling(rolling_window, min_periods=1).mean()
    return frame[output_columns]


def aerobic_efficiency_split(records: pd.DataFrame) -> tuple[float, float]:
    """Mean speed/HR efficiency for first vs second half of an activity."""
    df = records.dropna(subset=["hr", "pace_s_per_km"])
    df = df[(df["hr"] > 0) & (df["pace_s_per_km"] > 0)]
    if len(df) < 4:
        return float("nan"), float("nan")
    half = len(df) // 2
    a, b = df.iloc[:half], df.iloc[half:]
    ef_a = (1000 / a["pace_s_per_km"]).mean() / a["hr"].mean()
    ef_b = (1000 / b["pace_s_per_km"]).mean() / b["hr"].mean()
    return ef_a, ef_b


def aerobic_decoupling(records: pd.DataFrame) -> float:
    """HR drift: (efficiency_first_half − second_half) / first_half × 100 (%)."""
    ef_a, ef_b = aerobic_efficiency_split(records)
    if not ef_a or math.isnan(ef_a):
        return float("nan")
    return (ef_a - ef_b) / ef_a * 100.0


def time_in_zones(records: pd.DataFrame, bounds: list[float]) -> pd.DataFrame:
    """Seconds per HR zone (one sample ≈ one second).

    `bounds` are the upper edges of zones 1..n-1; the final zone is open-ended.
    Returns DataFrame[zone_index, seconds].
    """
    cols = ["zone_index", "seconds"]
    if records.empty or "hr" not in records:
        return pd.DataFrame(columns=cols)
    hr = records["hr"].dropna()
    edges = [-math.inf, *bounds, math.inf]
    counts = []
    for zi in range(len(edges) - 1):
        n = int(((hr > edges[zi]) & (hr <= edges[zi + 1])).sum())
        counts.append({"zone_index": zi + 1, "seconds": n})
    return pd.DataFrame(counts, columns=cols)


def vo2max_direction(
    vo2_trend: pd.Series,
    window_days: int = 42,
    deadband: float = C.VO2MAX_DEADBAND,
) -> str:
    """'up' | 'flat' | 'down' from the trend's net change over the last window.

    Uses net change with a deadband rather than a fitted slope: VO2max values
    are quantized, so tiny staircase steps must not read as trends.
    """
    s = vo2_trend.dropna()
    if s.empty:
        return "flat"
    cutoff = s.index.max() - pd.Timedelta(days=window_days)
    tail = s[s.index >= cutoff]
    if len(tail) < 2:
        return "flat"
    delta = float(tail.iloc[-1] - tail.iloc[0])
    if delta > deadband:
        return "up"
    if delta < -deadband:
        return "down"
    return "flat"
