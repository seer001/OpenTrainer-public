"""Routine training — what to do when there is no goal race (ADR-0013).

Every other path through this package starts from an A-race: `generator.build_plan`
needs a race date to lay out phases, and without a plan the product had nothing to
say about the next fortnight. But the scheduler underneath does not need a race.
Since ADR-0012 `schedule.build_week` takes trainable minutes plus an intensity
distribution and returns a week that satisfies that distribution by construction.
A race date only decides *which* distribution and where the taper goes.

So this module supplies the two things a plan was previously supplying — a weekly
budget and a week policy — and hands the rest to the same scheduler:

    anchor      = median realized minutes over the last 4 complete calendar weeks
    budget      = anchor x GROWTH^k x deload_scale, clipped to available time
    week policy = base-phase intent, deload every 4th calendar week

**The anchor is realized volume, not a stored target.** That is the whole design.
A remembered "current weekly target" ratchets away from what the athlete actually
does — the failure ADR-0012 documents, where a plan prescribed 6.0 h/week to an
athlete realizing 3.6 h. Anchoring on what was realized makes progression earned:
train the bigger weeks and the anchor rises with them; skip them and the next
cycle does not ask for more. It also keeps the menu stateless, which is what lets
it be recomputed every day without drifting from a rebuilt analysis.

**The cycle is anchored to the calendar, not to the day you looked.** The week
index counts real weeks since a fixed Monday, so the fourth week of every cycle is
a deload no matter which day the athlete opens the page. Deriving it from the
horizon instead (0, 1, 2...) would either never reach the deload cadence or move
it every morning.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import distribution, injury, schedule
from opentrainer.analysis.planning import philosophy as ph
from opentrainer.analysis.planning.profile import AthleteProfile

_WEEK = 7
# 1970-01-05 was a Monday. Any fixed Monday works; this one keeps the index
# positive for every date the product can hold.
_EPOCH_MONDAY = date(1970, 1, 5)

# How many complete calendar weeks the anchor reads. Four covers one full
# progression cycle, so a deload week contributes to the median exactly once —
# which is what holds the cycle-over-cycle gain near 1%/week rather than 2%.
ANCHOR_WEEKS = 4
ANCHOR_MIN_WEEKS = 2

# A week this far below the anchor was not a light week, it was a break. Set
# well under the philosophy's own deload scale (0.85) on purpose: at 0.85 normal
# week-to-week variation cancelled the scheduled deload almost every cycle. This
# guards the narrow case that matters — not stacking a deload on top of a return.
REALIZED_DELOAD_SHARE = 0.60
DELOAD_LOOKBACK_WEEKS = 3

# When the recent window collapses — a month off, a holiday, an injury — the
# anchor must not follow it to zero. Four minutes a week is not a conservative
# restart, it is no training at all, and nothing can be rebuilt from it. The
# athlete's own longer-run baseline is the floor, halved: the convention for
# returning to training, and still well below what they were doing.
RETURN_SHARE = 0.50

# Sports the routine can prescribe, in the vocabulary `library.prescribe` speaks.
SPORTS = ("running", "trail_running", "cycling")
_GROUP_TO_SPORT = {"run": "running", "cycle": "cycling"}
_SPORT_MEMBERS: Mapping[str, frozenset[str]] = {
    "running": frozenset(C.RUN_SPORTS),
    "trail_running": frozenset({"trail_running", "running"}),
    "cycling": frozenset(C.CYCLE_SPORTS),
}


@dataclass(frozen=True)
class RoutineWeek:
    """One calendar week of the routine, and whether it kept its own contract."""

    week_start: date
    week_kind: str  # "normal" | "deload"
    progression_step: int  # k: 0-based position in the build block; 0 in a deload
    budget_min: float
    scheduled_min: float
    load: float
    distribution: dict[str, float]
    distribution_target: dict[str, float]
    within_tolerance: bool
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class RoutineMenu:
    as_of: date
    days: int
    sport: str
    philosophy_id: str
    anchor_min: float
    anchor_source: str  # "realized" | "returning" | "baseline"
    growth_blocked: tuple[str, ...]
    sessions: tuple[schedule.ScheduledSession, ...]
    # Every session of every week built, including the days of the current week
    # that have already passed. The horizon shows what is left to do; adherence
    # has to be able to ask what this week was going to be.
    week_sessions: tuple[schedule.ScheduledSession, ...]
    weeks: tuple[RoutineWeek, ...]
    distribution: dict[str, float]
    distribution_target: dict[str, float]
    warnings: tuple[str, ...]


def _date_column(activities: pd.DataFrame) -> str | None:
    for column in ("local_date", "date"):
        if column in activities.columns:
            return column
    return None


def primary_sport(
    activities: pd.DataFrame,
    as_of: date,
    weeks: int = ANCHOR_WEEKS,
    fallback_weeks: int = C.PROFILE_LOOKBACK_WEEKS,
) -> tuple[str, dict[str, float], int]:
    """The sport that owns most of this athlete's recent training time.

    The window is the anchor's, not the profile's, and that matters: a
    twelve-week window keeps naming a sport for weeks after the athlete has
    stopped doing it, while the anchor — which reads four weeks — measures almost
    none of it. The result would be a near-zero weekly budget and an empty
    menu. **The sport prescribed and the volume anchored on have to be the same
    training.** Only when the recent window holds nothing does the longer one
    answer, so a fortnight off does not reset the athlete's sport.

    Returns the sport, each candidate's share, and the window those shares were
    measured over — the interface has to name the window it is quoting, and it is
    not always the same one. Trail running is kept apart from road running: the
    prescriptions differ (vertical metres rather than pace), so folding them
    together would hand a trail athlete road paces.
    """
    recent = _sport_shares(activities, as_of, weeks)
    if recent is not None:
        window = weeks
    else:
        recent, window = _sport_shares(activities, as_of, fallback_weeks), fallback_weeks
    if recent is None:
        return "running", {sport: 0.0 for sport in SPORTS}, weeks
    chosen = max(SPORTS, key=lambda sport: (recent[sport], -SPORTS.index(sport)))
    return chosen, recent, window


def _sport_shares(
    activities: pd.DataFrame, as_of: date, weeks: int
) -> dict[str, float] | None:
    """Share of training time per sport in the window, or None if it is empty."""
    shares = {sport: 0.0 for sport in SPORTS}
    date_column = _date_column(activities)
    if activities is None or activities.empty or date_column is None:
        return None
    if "duration_s" not in activities.columns or "sport" not in activities.columns:
        return None
    frame = activities[[date_column, "sport", "duration_s"]].dropna()
    stamps = pd.to_datetime(frame[date_column], errors="coerce")
    window = (stamps > pd.Timestamp(as_of - timedelta(days=_WEEK * weeks))) & (
        stamps <= pd.Timestamp(as_of)
    )
    frame = frame[window]
    if frame.empty:
        return None
    minutes = frame["duration_s"].astype("float64") / 60.0
    for sport, value in zip(frame["sport"], minutes, strict=True):
        name = str(sport).lower()
        if name == "trail_running":
            shares["trail_running"] += float(value)
            continue
        mapped = _GROUP_TO_SPORT.get(C.sport_group(name))
        if mapped is not None:
            shares[mapped] += float(value)
    total = sum(shares.values())
    if total <= 0:
        return None
    return {sport: shares[sport] / total for sport in SPORTS}


def sport_members(sport: str) -> frozenset[str]:
    """Activity sports that count as training for this routine sport."""
    return _SPORT_MEMBERS.get(sport, frozenset({sport}))


def week_start_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def calendar_week_index(monday: date) -> int:
    """Weeks since a fixed Monday — the cycle's only source of position."""
    return (monday - _EPOCH_MONDAY).days // _WEEK


def realized_weekly_minutes(
    activities: pd.DataFrame,
    as_of: date,
    sports: frozenset[str] | None = None,
    weeks: int = ANCHOR_WEEKS,
) -> pd.Series:
    """Realized training minutes per COMPLETE calendar week before ``as_of``.

    The current week is excluded on purpose: a Tuesday would otherwise read as a
    week where the athlete trained almost nothing, and the anchor would collapse
    every Monday morning. Weeks with no training are kept at zero — a fortnight
    off is real, not absent.
    """
    index = pd.date_range(
        end=pd.Timestamp(week_start_of(as_of) - timedelta(days=_WEEK)),
        periods=max(1, weeks),
        freq=f"{_WEEK}D",
    )
    empty = pd.Series(0.0, index=index, dtype="float64")
    date_column = _date_column(activities)
    if activities is None or activities.empty or date_column is None:
        return empty
    if "duration_s" not in activities.columns:
        return empty
    frame = activities
    if sports is not None and "sport" in frame.columns:
        frame = frame[frame["sport"].isin(sports)]
    frame = frame[[date_column, "duration_s"]].dropna()
    if frame.empty:
        return empty
    stamps = pd.to_datetime(frame[date_column], errors="coerce")
    mondays = stamps - pd.to_timedelta(stamps.dt.weekday, unit="D")
    minutes = frame["duration_s"].astype("float64") / 60.0
    totals = minutes.groupby(mondays.dt.normalize()).sum()
    return totals.reindex(index, fill_value=0.0).astype("float64")


def progression_anchor(
    realized: pd.Series, profile: AthleteProfile
) -> tuple[float, str]:
    """Weekly minutes the next cycle builds from, and where the number came from.

    The median of the last four complete weeks, which includes one deload week
    and so sits just above the block's opening week. Fewer than two complete
    weeks is not a training history; the inferred baseline stands in, and the
    source says so rather than presenting a seed as a measurement.

    A recent window that has collapsed gets a floor. A month away from a sport
    produces a median of a few minutes, and a budget that small schedules
    nothing at all — the athlete is handed an empty fortnight at
    exactly the moment they are trying to start again. Half the longer-run
    baseline is the restart, and the source says `returning` so the interface can
    explain the number rather than let it look like a measurement.
    """
    values = realized.dropna() if realized is not None else pd.Series(dtype="float64")
    trained = values[values > 0]
    baseline = max(0.0, float(profile.baseline_weekly_min))
    if len(trained) < ANCHOR_MIN_WEEKS:
        return baseline, "baseline"
    median = float(values.median())
    floor = baseline * RETURN_SHARE
    if median < floor:
        return floor, "returning"
    return median, "realized"


def cycle_position(
    monday: date, philosophy: ph.Philosophy | None = None
) -> tuple[int, bool]:
    """(progression step, scheduled deload) for one calendar week.

    ``k`` counts build weeks inside the cycle, so the budget grows across the
    block and resets when the deload lands. It never leaves the block: the deload
    week's own position would otherwise be handed on as a fourth build step if
    that deload were skipped, compounding growth past the three weeks the cycle
    is supposed to contain.
    """
    school = philosophy or ph.default()
    every = school.deload.every_n_weeks or 0
    index = calendar_week_index(monday)
    if every <= 0:
        return 0, False
    position = index % every
    return min(position, max(0, every - 2)), position == every - 1


def deload_already_taken(
    realized: pd.Series,
    anchor_min: float,
    weeks: int = DELOAD_LOOKBACK_WEEKS,
    share: float = REALIZED_DELOAD_SHARE,
) -> bool:
    """Whether a real recovery week has already happened recently.

    Asked of realized load rather than of the model's own past verdicts. Two
    reasons: replaying old verdicts would cost a readiness computation for every
    day of every week considered, and the question that matters is whether the
    athlete actually rested — not whether the engine once thought they should.
    """
    if anchor_min <= 0 or realized is None or realized.empty:
        return False
    recent = realized.dropna().iloc[-max(1, weeks) :]
    if recent.empty:
        return False
    return bool((recent <= anchor_min * share).any())


def growth_gates(
    *,
    blended: pd.DataFrame | None,
    as_of: date,
    recovery_week: bool,
    constraint: injury.InjuryConstraint | None = None,
    anchor_min: float,
    ceiling_min: float,
) -> tuple[str, ...]:
    """Reasons this week may not add volume, named rather than silently applied.

    Load is an output here, exactly as ADR-0012 has it: the CTL ramp and the form
    floor do not decide what gets scheduled, they decide whether the schedule is
    allowed to grow.
    """
    blocked: list[str] = []
    limit = constraint or injury.UNCONSTRAINED
    if blended is not None and not blended.empty and "ctl" in blended.columns:
        eligible = blended.loc[blended.index <= pd.Timestamp(as_of)]
        if len(eligible) > _WEEK:
            current = float(eligible["ctl"].iloc[-1])
            previous = float(eligible["ctl"].iloc[-1 - _WEEK])
            if previous > 0 and (current / previous - 1.0) * 100.0 > C.CTL_RAMP_CAP_PCT:
                blocked.append("growth_blocked_ctl_ramp")
        if (
            not eligible.empty
            and "tsb" in eligible.columns
            and float(eligible["tsb"].iloc[-1]) < C.TSB_FLOOR
        ):
            blocked.append("growth_blocked_form_below_floor")
    if recovery_week:
        blocked.append("growth_blocked_recovery_week")
    if limit is not injury.UNCONSTRAINED and limit.budget_scale < 1.0:
        blocked.append("growth_blocked_injury")
    if ceiling_min > 0 and anchor_min >= ceiling_min - 1e-6:
        blocked.append("growth_blocked_time_ceiling")
    return tuple(blocked)


def _policy_for(
    school: ph.Philosophy, sport: str, *, deload: bool
) -> schedule.WeekPolicy:
    """Ask the scheduler for the week shape this cycle has already decided on.

    ``policy_for`` can find a deload itself, from the plan-week index it is
    handed. Here the cycle is anchored to the calendar rather than to a plan, so
    the decision is made above and stated explicitly — `week_index=0` is simply
    an index that is never a scheduled deload, leaving `force_deload` as the only
    thing that can produce one.
    """
    return schedule.policy_for(
        "base", week_index=0, sport=sport, philosophy=school, force_deload=deload
    )


def _week_budget(
    *,
    anchor_min: float,
    step: int,
    deload: bool,
    blocked: bool,
    school: ph.Philosophy,
    ceiling_min: float,
) -> float:
    if anchor_min <= 0:
        return 0.0
    growth = 1.0 if blocked else C.WEEKLY_VOLUME_GROWTH_CAP**step
    budget = anchor_min * growth
    if deload:
        budget *= school.deload.volume_scale
    if ceiling_min > 0:
        budget = min(budget, ceiling_min)
    return budget


def build_routine(
    *,
    as_of: date,
    profile: AthleteProfile,
    sport: str = "running",
    vdot: float | None = None,
    ftp: float | None = None,
    days: int = 14,
    anchor_min: float | None = None,
    anchor_source: str = "baseline",
    philosophy: ph.Philosophy | None = None,
    constraint: injury.InjuryConstraint | None = None,
    force_recovery: bool = False,
    skip_scheduled_deload: bool = False,
    growth_blocked: Sequence[str] = (),
) -> RoutineMenu:
    """Schedule the next ``days`` days for an athlete with no goal race.

    Whole calendar weeks are built and then sliced to the horizon. Building only
    the remaining days of the current week would spread a week's budget across
    four days on a Thursday, and the sessions the athlete already saw yesterday
    would move — which matters here, because a session can be adopted and should
    not change under the athlete after they commit to it.
    """
    school = philosophy or ph.default()
    limit = constraint or injury.UNCONSTRAINED
    horizon_end = as_of + timedelta(days=max(1, days))
    anchor = float(anchor_min if anchor_min is not None else profile.baseline_weekly_min)
    blocked = tuple(growth_blocked)
    target = dict(school.intent("base").distribution)

    weeks: list[RoutineWeek] = []
    sessions: list[schedule.ScheduledSession] = []
    every_session: list[schedule.ScheduledSession] = []
    warnings: list[str] = []
    monday = week_start_of(as_of)
    while monday < horizon_end:
        step, scheduled_deload = cycle_position(monday, school)
        reactive = force_recovery and monday == week_start_of(as_of)
        deload = reactive or (scheduled_deload and not skip_scheduled_deload)
        policy = _policy_for(school, sport, deload=deload)
        budget = _week_budget(
            anchor_min=anchor,
            step=0 if deload else step,
            deload=deload,
            blocked=bool(blocked),
            school=school,
            ceiling_min=profile.ceiling_weekly_min,
        )
        built = schedule.build_week(
            profile,
            policy,
            budget,
            monday,
            vdot=vdot,
            sport=sport,
            ftp=ftp,
            constraint=limit,
        )
        weeks.append(
            RoutineWeek(
                week_start=monday,
                week_kind=policy.week_kind,
                progression_step=0 if deload else step,
                budget_min=built.budget_min,
                scheduled_min=built.scheduled_min,
                load=schedule.week_load(built),
                distribution=dict(built.check.actual),
                distribution_target=dict(built.check.target),
                within_tolerance=built.check.within_tolerance,
                warnings=built.warnings,
            )
        )
        every_session.extend(built.sessions)
        sessions.extend(
            session
            for session in built.sessions
            if as_of <= session.date < horizon_end
        )
        monday += timedelta(days=_WEEK)

    if profile.source == "default":
        warnings.append("profile_is_a_seed")
    if anchor_source == "baseline":
        warnings.append("anchor_from_baseline")
    if anchor_source == "returning":
        warnings.append("anchor_from_return")
    if "growth_blocked_time_ceiling" in blocked:
        warnings.append("volume_at_time_ceiling")
    if not sessions:
        warnings.append("no_sessions_scheduled")

    sessions.sort(key=lambda session: session.date)
    every_session.sort(key=lambda session: session.date)
    return RoutineMenu(
        as_of=as_of,
        days=days,
        sport=sport,
        philosophy_id=school.id,
        anchor_min=anchor,
        anchor_source=anchor_source,
        growth_blocked=blocked,
        sessions=tuple(sessions),
        week_sessions=tuple(every_session),
        weeks=tuple(weeks),
        # Reported, not asserted. The window holds a part-week and may hold a
        # deload, so checking it against a single target would fail a menu that
        # is behaving exactly as designed; each week carries its own verdict.
        distribution=distribution.shares(sessions),
        distribution_target=target,
        warnings=tuple(warnings),
    )
