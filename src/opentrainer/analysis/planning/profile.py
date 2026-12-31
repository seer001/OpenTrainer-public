"""Trainable-time profile — when the athlete can train, and how much they actually do.

ADR-0012 separates two numbers the old generator conflated into `weekly_hours`:

* ``capacity_min`` (per weekday) — how long this athlete *can* train on that day.
* ``baseline_weekly_min`` — how much they *actually* do in a week.

Prescribing from capacity is why the previous engine issued 6.0 h weeks to an
athlete realizing 3.6 h. The plan starts from the baseline and grows toward the
ceiling; it never opens at the ceiling.

Everything here is inferred from history as a *starting point*. A profile the
athlete edited wins over an inferred one — inference proposes, it does not decide.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta

import pandas as pd

from opentrainer.analysis import constants as C

_WEEK = 7


@dataclass(frozen=True)
class DayCapacity:
    """One trainable weekday. ``weekday`` is 0=Monday .. 6=Sunday."""

    weekday: int
    capacity_min: float
    frequency: float  # share of observed weeks that had a session on this weekday


@dataclass(frozen=True)
class AthleteProfile:
    days: tuple[DayCapacity, ...]
    long_day: int | None
    baseline_weekly_min: float
    ceiling_weekly_min: float
    session_floor_min: float
    source: str  # "inferred" | "default" | "user"
    observed_weeks: int
    # Longest single session in the recent window. The scheduler caps any session
    # against this rather than against a weekly percentage: a single-session spike
    # beat both ACWR and week-to-week ratio as an injury signal on 588,071
    # recorded sessions (evidence.frandsen_2025_session_spike).
    longest_recent_min: float | None = None

    @property
    def weekdays(self) -> tuple[int, ...]:
        return tuple(d.weekday for d in self.days)

    def capacity_of(self, weekday: int) -> float:
        for day in self.days:
            if day.weekday == weekday:
                return day.capacity_min
        return 0.0


def default_profile() -> AthleteProfile:
    """Seed profile for an athlete with no usable history.

    Deliberately modest: five trainable days, a weekend long session, and a
    weekly baseline a beginner can actually hold. ``source`` says "default" so
    the interface can ask rather than pretend this was measured.
    """
    days = tuple(
        DayCapacity(weekday=wd, capacity_min=minutes, frequency=1.0)
        for wd, minutes in C.PROFILE_DEFAULT_DAYS
    )
    ceiling = sum(d.capacity_min for d in days)
    return AthleteProfile(
        days=days,
        long_day=C.PROFILE_DEFAULT_LONG_DAY,
        baseline_weekly_min=min(C.PROFILE_DEFAULT_BASELINE_MIN, ceiling),
        ceiling_weekly_min=ceiling,
        session_floor_min=C.PROFILE_SESSION_FLOOR_MIN,
        source="default",
        observed_weeks=0,
        longest_recent_min=None,
    )


def _daily_minutes(
    activities: pd.DataFrame, as_of: date, weeks: int, sports: frozenset[str] | None
) -> pd.DataFrame:
    """Per (week, weekday) training minutes inside the lookback window."""
    if activities is None or activities.empty:
        return pd.DataFrame(columns=["week", "weekday", "minutes"])
    frame = activities
    if sports is not None and "sport" in frame.columns:
        frame = frame[frame["sport"].isin(sports)]
    date_col = "local_date" if "local_date" in frame.columns else "date"
    if date_col not in frame.columns or "duration_s" not in frame.columns:
        return pd.DataFrame(columns=["week", "weekday", "minutes"])
    frame = frame[[date_col, "duration_s"]].dropna()
    if frame.empty:
        return pd.DataFrame(columns=["week", "weekday", "minutes"])
    stamps = pd.to_datetime(frame[date_col])
    window_start = pd.Timestamp(as_of - timedelta(days=_WEEK * weeks))
    keep = (stamps >= window_start) & (stamps <= pd.Timestamp(as_of))
    frame, stamps = frame[keep], stamps[keep]
    if frame.empty:
        return pd.DataFrame(columns=["week", "weekday", "minutes"])
    out = pd.DataFrame(
        {
            "week": stamps.dt.to_period("W").astype(str).to_numpy(),
            "weekday": stamps.dt.weekday.to_numpy(),
            "minutes": (frame["duration_s"].astype("float64") / 60.0).to_numpy(),
        }
    )
    return out.groupby(["week", "weekday"], as_index=False)["minutes"].sum()


def _observed_weeks(activities: pd.DataFrame, as_of: date, weeks: int) -> int:
    """Calendar weeks the athlete could have trained in, not weeks they did.

    Counting only weeks *with* activities would make a four-week gap look like
    perfect attendance. The window is clipped to the first activity so a new
    athlete's frequencies are not diluted by history that does not exist.
    """
    window_start = as_of - timedelta(days=_WEEK * weeks)
    date_col = "local_date" if "local_date" in activities.columns else "date"
    stamps = pd.to_datetime(activities[date_col]).dropna()
    if not stamps.empty:
        first = stamps.min().date()
        window_start = max(window_start, first)
    span_days = (as_of - window_start).days + 1
    return max(1, round(span_days / _WEEK))


def infer_profile(
    activities: pd.DataFrame,
    as_of: date,
    *,
    primary_sports: frozenset[str] | None = None,
    weeks: int = C.PROFILE_LOOKBACK_WEEKS,
    frequency_threshold: float = C.PROFILE_FREQUENCY_THRESHOLD,
) -> AthleteProfile:
    """Infer a trainable-time profile from the last ``weeks`` of training.

    The two numbers come from different samples, on purpose:

    * **Windows** (which days, how long, which is the long day) come from ALL
      training. Cross-training occupies the same slots in a life, so it is
      evidence about when this athlete can train — even though the plan will not
      schedule it (ADR-0012 §4). Inferring windows from the primary sport alone
      loses days that exist, and can pick the wrong long day.
    * **The weekly baseline** comes from ``primary_sports``, because that is what
      the plan will actually prescribe. The gap between the two is the room the
      plan has to grow into.
    """
    if activities is None or activities.empty:
        return default_profile()
    daily = _daily_minutes(activities, as_of, weeks, None)
    if daily.empty:
        return default_profile()
    observed = _observed_weeks(activities, as_of, weeks)
    primary = (
        daily
        if primary_sports is None
        else _daily_minutes(activities, as_of, weeks, primary_sports)
    )

    days: list[DayCapacity] = []
    for weekday in range(_WEEK):
        rows = daily[daily["weekday"] == weekday]["minutes"]
        if rows.empty:
            continue
        frequency = min(1.0, len(rows) / observed)
        if frequency < frequency_threshold:
            continue
        days.append(
            DayCapacity(
                weekday=weekday,
                capacity_min=float(rows.median()),
                frequency=float(frequency),
            )
        )
    if not days:
        return default_profile()

    source_for_baseline = primary if not primary.empty else daily
    weekly_totals = source_for_baseline.groupby("week")["minutes"].sum()
    # Weeks with no primary-sport training are real weeks at zero, not absent
    # weeks. Dropping them would read a month off as a month of normal training.
    observed_weekly = weekly_totals.reindex(
        daily["week"].drop_duplicates(), fill_value=0.0
    )
    ceiling = sum(d.capacity_min for d in days)
    baseline = float(observed_weekly.median())
    # A baseline above the ceiling means the athlete trains more days than the
    # frequency threshold admitted. Trust the realized total; the ceiling rises
    # with it rather than capping the plan below what they already do.
    ceiling = max(ceiling, baseline)
    floor = _session_floor(daily)
    # A weekday this athlete trains on most weeks cannot be too short to count as
    # a session. The floor is a percentile heuristic over all sessions; the day's
    # capacity is a measurement of that day. When they disagree the measurement
    # wins, because letting the heuristic win made the day unschedulable — a
    # 38-minute Friday sat empty in every week against a 40-minute floor, and its
    # minutes were reported as an unfillable budget rather than trained.
    floor = max(C.PROFILE_SESSION_FLOOR_MIN, min(floor, min(d.capacity_min for d in days)))
    return AthleteProfile(
        days=tuple(days),
        long_day=max(days, key=lambda d: (d.capacity_min, d.frequency)).weekday,
        baseline_weekly_min=baseline,
        ceiling_weekly_min=ceiling,
        session_floor_min=floor,
        source="inferred",
        observed_weeks=observed,
        longest_recent_min=_longest_recent(activities, as_of),
    )


def _longest_recent(activities: pd.DataFrame, as_of: date) -> float | None:
    """Longest SINGLE session in the lookback window, in minutes.

    Deliberately per-activity rather than per-day: the finding is about one
    session's length, and summing a double day would invent a spike the athlete
    never ran in one go.
    """
    date_col = "local_date" if "local_date" in activities.columns else "date"
    if date_col not in activities.columns or "duration_s" not in activities.columns:
        return None
    stamps = pd.to_datetime(activities[date_col], errors="coerce")
    window = (
        stamps >= pd.Timestamp(as_of - timedelta(days=C.SESSION_SPIKE_LOOKBACK_DAYS))
    ) & (stamps <= pd.Timestamp(as_of))
    recent = activities.loc[window, "duration_s"].dropna()
    if recent.empty:
        return None
    return float(recent.max()) / 60.0


def _session_floor(daily: pd.DataFrame) -> float:
    """Shortest session this athlete treats as worth doing (10th percentile)."""
    quantile = float(daily["minutes"].quantile(0.10))
    return float(
        min(
            C.PROFILE_SESSION_FLOOR_MAX,
            max(C.PROFILE_SESSION_FLOOR_MIN, quantile),
        )
    )


def with_overrides(
    profile: AthleteProfile,
    *,
    days: dict[int, float] | None = None,
    long_day: int | None = None,
    baseline_weekly_min: float | None = None,
) -> AthleteProfile:
    """Apply athlete edits. Any edit marks the whole profile as user-owned."""
    updated = profile
    if days is not None:
        entries = tuple(
            # A day the athlete declared has frequency 1.0 by definition: they are
            # stating intent, not reporting a measurement.
            DayCapacity(weekday=weekday, capacity_min=float(minutes), frequency=1.0)
            for weekday, minutes in sorted(days.items())
            if minutes > 0
        )
        if entries:
            updated = replace(
                updated,
                days=entries,
                ceiling_weekly_min=sum(d.capacity_min for d in entries),
            )
    if long_day is not None:
        updated = replace(updated, long_day=long_day)
    if baseline_weekly_min is not None:
        updated = replace(updated, baseline_weekly_min=float(baseline_weekly_min))
    if updated.long_day is not None and updated.long_day not in updated.weekdays:
        updated = replace(
            updated,
            long_day=(
                max(updated.days, key=lambda d: d.capacity_min).weekday
                if updated.days
                else None
            ),
        )
    updated = replace(
        updated,
        baseline_weekly_min=min(updated.baseline_weekly_min, updated.ceiling_weekly_min),
    )
    return replace(updated, source="user") if updated != profile else profile
