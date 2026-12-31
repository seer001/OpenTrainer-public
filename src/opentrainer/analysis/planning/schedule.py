"""Time-driven weekly scheduler (ADR-0012, replaces generator.weekly_microcycle).

The old scheduler read a load target, inverted it into duration, then clamped the
result between a time budget above and per-session floors below. With a small
budget those two clamps met and the plan became a constant: ten identical weeks,
no deload, no taper, and 44% hard time under a phase advertising 15%.

This one runs the other way. The week's minutes come from the athlete's trainable
time; the intensity-distribution target says how those minutes are split; the
sessions are sized to fill that split. Load is computed at the end and used to
check the ramp, never to decide the shape.

Because the main set of every quality session is sized directly from the z2/z3
budget, the distribution is satisfied *by construction*. `distribution.verify`
then catches the cases where per-day capacity made it impossible — which is a
report, not a silent flattening.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import distribution, injury, library
from opentrainer.analysis.planning import philosophy as ph
from opentrainer.analysis.planning.profile import AthleteProfile

_WEEK = 7

# Quality types per zone, per phase. A base phase does its hard work as tempo and
# short reps; a peak phase sharpens to cruise intervals and VO2.
_QUALITY_TYPES: dict[str, dict[str, dict[str, str]]] = {
    "running": {
        "base": {"z2": "tempo", "z3": "reps"},
        "build": {"z2": "tempo", "z3": "vo2"},
        "peak": {"z2": "cruise", "z3": "vo2"},
        "taper": {"z2": "cruise", "z3": "vo2"},
    },
    "trail_running": {
        "base": {"z2": "tempo", "z3": "reps"},
        "build": {"z2": "tempo", "z3": "climb"},
        "peak": {"z2": "tempo", "z3": "climb"},
        "taper": {"z2": "tempo", "z3": "vo2"},
    },
    "cycling": {
        "base": {"z2": "sweetspot", "z3": "vo2"},
        "build": {"z2": "threshold", "z3": "vo2"},
        "peak": {"z2": "threshold", "z3": "vo2"},
        "taper": {"z2": "threshold", "z3": "vo2"},
    },
}
# Ability focus overrides the phase default for the zone it belongs to.
_FOCUS_TYPES: dict[str, tuple[str, str]] = {  # ability -> (zone, running type)
    "threshold": ("z2", "cruise"),
    "vo2max": ("z3", "vo2"),
    "anaerobic": ("z3", "reps"),
    "neuromuscular": ("z3", "reps"),
    "aerobic_endurance": ("z2", "tempo"),
    "durability": ("z2", "tempo"),
}


@dataclass(frozen=True)
class WeekPolicy:
    """What this particular week is trying to be."""

    distribution: Mapping[str, float]
    quality_slots: int
    z2_type: str
    z3_type: str
    long_fraction: float
    week_kind: str  # "normal" | "deload" | "taper" | "race"
    philosophy_id: str = ph.DEFAULT_ID
    long_scale: float = 1.0  # deload trim applied to the long session


@dataclass(frozen=True)
class ScheduledSession:
    date: date
    sport: str
    workout_type: str
    prescription: dict
    target_load: float
    target_duration_s: float


@dataclass(frozen=True)
class ScheduledWeek:
    week_start: date
    sessions: tuple[ScheduledSession, ...]
    budget_min: float
    scheduled_min: float
    check: distribution.DistributionCheck
    warnings: tuple[str, ...]


# Not every sport can run every workout type. A philosophy names types in running
# vocabulary; this translates them to something the library can actually
# prescribe, rather than silently falling through to an easy session.
_SPORT_EQUIVALENT: dict[str, dict[str, str]] = {
    "cycling": {"tempo": "sweetspot", "cruise": "threshold", "climb": "vo2", "reps": "vo2"},
    "trail_running": {"cruise": "tempo", "sweetspot": "tempo", "threshold": "tempo"},
    "running": {"climb": "vo2", "sweetspot": "tempo", "threshold": "cruise"},
}


def sport_type(workout_type: str, sport: str) -> str:
    """The nearest workout type this sport can actually prescribe."""
    return _SPORT_EQUIVALENT.get(sport, {}).get(workout_type, workout_type)


def policy_for(
    phase_type: str,
    *,
    week_index: int,
    ability_focus: str | None = None,
    sport: str = "running",
    taper_weeks_remaining: int | None = None,
    philosophy: ph.Philosophy | None = None,
    force_deload: bool = False,
) -> WeekPolicy:
    """Resolve the week's intent from its phase, its position, and the philosophy.

    ``week_index`` is the week's index within the whole plan, which is what the
    scheduled deload cadence counts. ``taper_weeks_remaining`` is set only inside
    a taper. ``force_deload`` lets the athlete's measured state call a recovery
    week early — the reactive half of a hybrid deload policy, which is what the
    evidence supports over a pure calendar (see `evidence.deload_2024_rct`).
    """
    school = philosophy or ph.default()
    key = phase_type if phase_type in ph.PHASES else "base"
    intent = school.intent(key)
    dist = dict(intent.distribution)
    z2_type = sport_type(intent.z2_type, sport)
    z3_type = sport_type(intent.z3_type, sport)
    if ability_focus in _FOCUS_TYPES:
        zone, workout = _FOCUS_TYPES[ability_focus]
        if zone == "z2":
            z2_type = sport_type(workout, sport)
        else:
            z3_type = sport_type(workout, sport)

    slots = intent.quality_slots
    kind, long_scale = "normal", 1.0
    deload = school.deload
    scheduled_deload = (
        deload.mode in ("scheduled", "hybrid")
        and deload.every_n_weeks
        and phase_type in ("base", "build")
        and (week_index + 1) % deload.every_n_weeks == 0
    )
    reactive_deload = force_deload and deload.mode in ("reactive", "hybrid")
    if taper_weeks_remaining is not None:
        kind = "taper"
    elif scheduled_deload or reactive_deload:
        kind, long_scale = "deload", deload.long_scale
        if deload.drop_quality:
            slots = 0
            # A deload keeps the phase's shape but does none of its hard work;
            # the freed minutes fall to z1 rather than being cut from the week.
            dist = {"z1": 1.0, "z2": 0.0, "z3": 0.0}
    return WeekPolicy(
        distribution=dist,
        quality_slots=slots,
        z2_type=z2_type,
        z3_type=z3_type,
        long_fraction=C.LONG_SESSION_FRACTION,
        week_kind=kind,
        philosophy_id=school.id,
        long_scale=long_scale,
    )


def constrained_policy(
    policy: WeekPolicy, constraint: injury.InjuryConstraint
) -> WeekPolicy:
    """Narrow a week's intent to what an injury permits.

    Time in a forbidden zone folds down to z1, never sideways. Moving a banned
    VO2 allocation into threshold work would keep the same minutes and call it a
    restriction — the point of taking intensity away is that it is gone.
    """
    if constraint.max_zone == "z3" and constraint.allow_long:
        return policy
    dist = dict(policy.distribution)
    if constraint.max_zone == "z1":
        dist = {"z1": 1.0, "z2": 0.0, "z3": 0.0}
    elif constraint.max_zone == "z2":
        dist = {"z1": dist.get("z1", 0.0) + dist.get("z3", 0.0),
                "z2": dist.get("z2", 0.0), "z3": 0.0}
    return replace(
        policy,
        distribution=dist,
        quality_slots=0 if constraint.max_zone == "z1" else policy.quality_slots,
        long_fraction=policy.long_fraction if constraint.allow_long else 0.0,
    )


def taper_scale(
    weeks_remaining: int, taper_weeks: int, philosophy: ph.Philosophy | None = None
) -> float:
    """Volume multiplier for a taper week. Volume falls; the policy keeps intensity."""
    if taper_weeks <= 0:
        return 1.0
    table = (philosophy or ph.default()).taper.volume_scale
    # Align the tail of the table with race week so a 1-week taper uses the
    # sharpest cut and a 3-week taper walks the whole ramp down.
    index = len(table) - min(weeks_remaining, len(table))
    return table[max(0, min(index, len(table) - 1))]


def _circular_distance(a: int, b: int) -> int:
    gap = abs(a - b)
    return min(gap, _WEEK - gap)


def _spread_days(candidates: Sequence[int], anchors: Sequence[int], count: int) -> list[int]:
    """Pick `count` days spaced as far as possible from the anchors and each other."""
    pool = sorted(d for d in candidates if d not in anchors)
    chosen: list[int] = []
    for _ in range(min(count, len(pool))):
        taken = list(anchors) + chosen
        if taken:
            best = max(pool, key=lambda d: min(_circular_distance(d, t) for t in taken))
        else:
            best = pool[0]
        chosen.append(best)
        pool.remove(best)
    return sorted(chosen)


def _place_quality(
    wanted: Sequence[tuple[str, float]],
    capacity: Mapping[int, float],
    anchors: Sequence[int],
) -> tuple[dict[int, tuple[str, float]], dict[str, float]]:
    """Assign quality sessions to days, longest session first.

    Spacing alone is not enough: it can put a VO2 session on a day too short to
    hold it and silently lose a third of the interval time. Each session
    first restricts itself to days that can hold it, and only then picks the
    best-spaced of those.
    """
    placed: dict[int, tuple[str, float]] = {}
    unplaced: dict[str, float] = {"z2": 0.0, "z3": 0.0}
    taken = list(anchors)
    remaining_days = sorted(d for d in capacity if d not in anchors)
    wanted = _split_oversized(wanted, capacity, anchors)
    for workout_type, main_min in sorted(wanted, key=lambda item: -item[1]):
        zone = distribution.zone_of(workout_type) or "z2"
        if main_min < C.QUALITY_MAIN_MIN_MINUTES or not remaining_days:
            unplaced[zone] += main_min
            continue
        slot = library.total_for_main_min(main_min)
        viable = [d for d in remaining_days if capacity[d] >= slot]
        pool = viable or remaining_days
        if not viable:
            # Nothing can hold this session, so it is being cut whatever day it
            # lands on. Spacing is a luxury at that point; the largest day is the
            # one that keeps the most of the prescription.
            day = max(pool, key=lambda d: (capacity[d], -d))
        elif taken:
            day = max(
                pool,
                key=lambda d: (min(_circular_distance(d, t) for t in taken), capacity[d]),
            )
        else:
            day = max(pool, key=lambda d: (capacity[d], -d))
        granted = min(slot, capacity[day])
        if granted <= 0:
            unplaced[zone] += main_min
            continue
        placed[day] = (workout_type, granted)
        # Whatever the day could not hold still needs reporting; it did not vanish.
        unplaced[zone] += max(0.0, main_min - _main_of(granted))
        remaining_days.remove(day)
        taken.append(day)
    return placed, unplaced


def _split_oversized(
    wanted: Sequence[tuple[str, float]],
    capacity: Mapping[int, float],
    anchors: Sequence[int],
) -> list[tuple[str, float]]:
    """Halve any quality session too long for the athlete's longest free day.

    Truncating it instead would quietly drop main-set time — a 30-minute VO2
    target can land as 20 minutes on a short day. Two 15-minute
    sets across two days deliver the prescribed work and are the better session
    besides.

    But only when the extra day buys a real set's worth of work. A split costs a
    whole training day, and a quality day is sized by the distribution rather
    than filled to capacity, so the rest of that day's minutes leave the week.
    Splitting to rescue ninety seconds of threshold work made a LARGER budget
    schedule LESS work — 281 minutes produced a 234-minute week where 260
    produced 260 — which is the opposite of a progression. So the comparison is
    what each option actually delivers, and the gain has to clear the same
    minimum a standalone session has to clear.
    """
    free = sorted((capacity[day] for day in capacity if day not in anchors), reverse=True)
    if not free:
        return list(wanted)
    out: list[tuple[str, float]] = []
    for workout_type, main_min in wanted:
        parts = 1
        while (
            parts < len(free)
            and main_min / (parts + 1) >= C.QUALITY_MAIN_MIN_MINUTES
            and _delivered_main(main_min, parts + 1, free)
            >= _delivered_main(main_min, parts, free) + C.QUALITY_MAIN_MIN_MINUTES
        ):
            parts += 1
        out.extend((workout_type, main_min / parts) for _ in range(parts))
    return out


def _delivered_main(main_min: float, parts: int, free_desc: Sequence[float]) -> float:
    """Main-set minutes this many parts would actually deliver.

    A session too long for its day is not shortened by the overflow: below a
    50-minute slot only half the minutes are main set, so a 59-minute slot cut to
    44 delivers 22 rather than 34. Comparing delivered minutes rather than
    overflow is what makes the split decision reflect the athlete's days.
    """
    slot = library.total_for_main_min(main_min / parts)
    return sum(
        _main_of(min(slot, free_desc[index] if index < len(free_desc) else 0.0))
        for index in range(parts)
    )


def _main_of(slot_min: float) -> float:
    """Main-set minutes inside a quality slot of `slot_min` (inverse of total_for_main_min)."""
    if slot_min <= 0:
        return 0.0
    return slot_min - 25.0 if slot_min >= 50.0 else slot_min / 2.0


def _split_slots(
    slots: int, z2_min: float, z3_min: float, max_slots: int
) -> tuple[int, int]:
    """Divide quality slots between the two hard zones by how much each is owed.

    ``slots`` is the philosophy's guidance on how many quality days a week should
    hold; ``max_slots`` is how many days are actually free for one. When a zone is
    owed a full session's worth of work but rounding gave it no slot, the week
    grows by a day rather than forfeiting those minutes to z1 — a pyramidal taper
    asking for 12% z2 and 8% z3 in a single slot otherwise dropped the whole z3
    prescription and missed the target it had just been handed.
    """
    hard = z2_min + z3_min
    if slots <= 0 or hard <= 0:
        return 0, 0
    # Splitting 18 minutes of threshold work across two slots gives two 9-minute
    # main sets, both below the minimum, and both are then dropped. Fewer, real
    # sessions beat more that do not survive placement.
    slots = max(1, min(slots, int(hard // C.QUALITY_MAIN_MIN_MINUTES)))
    n_z3 = max(0, min(slots, int(round(slots * z3_min / hard))))
    n_z2 = slots - n_z3
    # With slots to spare, neither zone owed real minutes goes unrepresented.
    if z3_min > 0 and n_z3 == 0 and n_z2 > 1:
        n_z3, n_z2 = 1, n_z2 - 1
    if z2_min > 0 and n_z2 == 0 and n_z3 > 1:
        n_z2, n_z3 = 1, n_z3 - 1
    total = n_z2 + n_z3
    if z2_min >= C.QUALITY_MAIN_MIN_MINUTES and n_z2 == 0 and total < max_slots:
        n_z2, total = 1, total + 1
    if z3_min >= C.QUALITY_MAIN_MIN_MINUTES and n_z3 == 0 and total < max_slots:
        n_z3 = 1
    return n_z2, n_z3


def build_week(
    profile: AthleteProfile,
    policy: WeekPolicy,
    week_budget_min: float,
    week_start: date,
    *,
    vdot: float | None = None,
    sport: str = "running",
    ftp: float | None = None,
    constraint: injury.InjuryConstraint | None = None,
) -> ScheduledWeek:
    """Schedule one week inside the athlete's trainable time.

    ``constraint`` narrows what an injury permits. It scales the budget, caps the
    top zone, may remove the long session, and may move the whole week to a
    cross-training sport — which is the one use cross-training has evidence for.
    """
    warnings: list[str] = []
    limit = constraint or injury.UNCONSTRAINED
    if limit is not injury.UNCONSTRAINED:
        policy = constrained_policy(policy, limit)
        week_budget_min = float(week_budget_min) * limit.budget_scale
        warnings.extend(limit.reasons)
        if limit.suspend_primary_sport:
            if limit.offload_sport is None:
                empty = distribution.verify(
                    [], policy.distribution, tolerance=C.DISTRIBUTION_TOLERANCE
                )
                return ScheduledWeek(
                    week_start, (), 0.0, 0.0, empty, tuple(warnings) + ("no_training_scheduled",)
                )
            sport = limit.offload_sport
    budget = max(0.0, min(float(week_budget_min), profile.ceiling_weekly_min))
    if budget <= 0 or not profile.days:
        empty = distribution.verify([], policy.distribution, tolerance=C.DISTRIBUTION_TOLERANCE)
        return ScheduledWeek(week_start, (), budget, 0.0, empty, ("no_trainable_time",))

    capacity = {day.weekday: day.capacity_min for day in profile.days}
    floor = profile.session_floor_min
    if limit.session_cap_min is not None:
        # The floor exists to stop junk-short sessions for a healthy athlete.
        # A returning athlete's sessions are deliberately short, and letting the
        # floor win there scheduled an empty week for stage 1 of a return.
        floor = min(floor, limit.session_cap_min)
    # The single-session guardrail applies to every week, not only injured ones.
    # It caps how long any one session may be relative to the athlete's own
    # recent longest — the measure that beat both ACWR and week-to-week ratio.
    spike_cap = injury.session_spike_cap(profile.longest_recent_min)
    if limit.session_cap_min is not None:
        spike_cap = min(spike_cap, limit.session_cap_min) if spike_cap else limit.session_cap_min
    if spike_cap is not None:
        capacity = {day: min(minutes, spike_cap) for day, minutes in capacity.items()}
        if any(day.capacity_min > spike_cap for day in profile.days):
            warnings.append("session_capped_to_recent_longest")
    plan: dict[int, tuple[str, float]] = {}  # weekday -> (type, minutes)

    # --- Long session -------------------------------------------------------
    long_day = profile.long_day if profile.long_day in capacity else None
    if long_day is not None and policy.week_kind != "race":
        wanted = budget * min(policy.long_fraction, C.LONG_SESSION_FRACTION_MAX)
        if policy.week_kind == "deload":
            wanted *= policy.long_scale
        long_min = min(wanted, capacity[long_day])
        if long_min >= floor:
            plan[long_day] = ("long", long_min)
        else:
            long_day = None  # too small to be a long run; it becomes an easy day

    # --- Quality sessions ---------------------------------------------------
    z2_min = budget * float(policy.distribution.get("z2", 0.0))
    z3_min = budget * float(policy.distribution.get("z3", 0.0))
    # Leave the long day out and keep at least one easy day: a week of nothing
    # but quality is not what any philosophy here prescribes.
    max_slots = max(1, len(capacity) - (1 if long_day is not None else 0) - 1)
    n_z2, n_z3 = _split_slots(policy.quality_slots, z2_min, z3_min, max_slots)
    wanted_quality = [(policy.z3_type, z3_min / n_z3) for _ in range(n_z3)]
    wanted_quality += [(policy.z2_type, z2_min / n_z2) for _ in range(n_z2)]

    anchors = [long_day] if long_day is not None else []
    placed, unplaced = _place_quality(wanted_quality, capacity, anchors)
    plan.update(placed)
    # A zone granted no slot still owes its minutes. Without this they vanish
    # before placement ever sees them, and the week fails its own distribution
    # with nothing to explain why.
    if n_z3 == 0:
        unplaced["z3"] += z3_min
    if n_z2 == 0:
        unplaced["z2"] += z2_min
    if sum(unplaced.values()) >= C.QUALITY_MAIN_MIN_MINUTES:
        warnings.append("quality_time_unplaced")

    # --- Easy fill ----------------------------------------------------------
    used = sum(minutes for _, minutes in plan.values())
    remaining = max(0.0, budget - used)
    easy_days = [d for d in sorted(capacity) if d not in plan]
    if easy_days and remaining > 0:
        allocation = _allocate_easy(easy_days, capacity, remaining, floor)
        for weekday, minutes in allocation.items():
            plan[weekday] = ("easy", minutes)
            remaining -= minutes
    if remaining > 0 and plan:
        # A remainder too small to be its own session is added to the longest z1
        # session already scheduled rather than discarded — the budget is the
        # athlete's time, and quietly dropping 20 minutes of it is a shortfall
        # the plan would never explain.
        z1_days = [
            d for d, (workout_type, _) in plan.items()
            if distribution.zone_of(workout_type) == "z1"
        ]
        if z1_days:
            target = max(z1_days, key=lambda d: plan[d][1])
            workout_type, minutes = plan[target]
            topped = min(capacity[target], minutes + remaining)
            plan[target] = (workout_type, topped)
            remaining -= topped - minutes
    if remaining > floor * 0.5:
        warnings.append("budget_unfilled")

    sessions = tuple(
        _to_session(week_start, weekday, workout_type, minutes, sport, vdot, ftp)
        for weekday, (workout_type, minutes) in sorted(plan.items())
    )
    sessions = _attach_strides(sessions, unplaced["z3"])
    check = distribution.verify(
        sessions, policy.distribution, tolerance=C.DISTRIBUTION_TOLERANCE
    )
    if not check.within_tolerance and check.worst_zone:
        warnings.append(f"distribution_off_{check.worst_zone}")
    return ScheduledWeek(
        week_start=week_start,
        sessions=sessions,
        budget_min=budget,
        scheduled_min=sum(s.target_duration_s for s in sessions) / 60.0,
        check=check,
        warnings=tuple(warnings),
    )


def _attach_strides(
    sessions: tuple[ScheduledSession, ...], owed_z3_min: float
) -> tuple[ScheduledSession, ...]:
    """Deliver a sub-session dose of high intensity as strides on an easy day.

    A phase can owe less z3 than a standalone session needs — 5% of a 110-minute
    week is about five minutes. The old behaviour dropped it, which quietly moved
    the whole week into z1 and failed the distribution it had just been given.
    Strides at the end of an easy run are how that dose is actually run.
    """
    if owed_z3_min < C.STRIDES_MIN_MINUTES or owed_z3_min >= C.QUALITY_MAIN_MIN_MINUTES:
        return sessions
    candidates = [
        index
        for index, session in enumerate(sessions)
        if session.workout_type in ("easy", "long")
    ]
    if not candidates:
        return sessions
    # The longest easy session carries them best: strides belong at the end of a
    # run the athlete is already relaxed in.
    target = max(candidates, key=lambda i: sessions[i].target_duration_s)
    chosen = sessions[target]
    updated = replace(
        chosen, prescription=library.add_strides(chosen.prescription, owed_z3_min)
    )
    return sessions[:target] + (updated,) + sessions[target + 1 :]


def _allocate_easy(
    easy_days: Sequence[int], capacity: Mapping[int, float], remaining: float, floor: float
) -> dict[int, float]:
    """Spread the easy remainder across as many days as can hold a real session.

    Water-filling, not greedy. Handing each day `min(capacity, what is left)` in
    turn starves the last day below the floor and then discards its minutes; that
    can turn a deload week for a six-day-a-week athlete into two sessions, which
    is a break, not a deload.

    Days that cannot hold a session at all are excluded up front, so capping a
    day never pushes another below the floor.
    """
    usable = [d for d in easy_days if capacity[d] >= floor]
    if not usable or remaining <= 0:
        return {}
    count = len(usable) if floor <= 0 else min(len(usable), int(remaining // floor))
    if count < 1:
        return {}
    active = sorted(usable, key=lambda d: (-capacity[d], d))[:count]
    allocation: dict[int, float] = {}
    pool = remaining
    while active:
        share = pool / len(active)
        capped = [d for d in active if capacity[d] < share]
        if not capped:
            for day in active:
                allocation[day] = share
            break
        for day in capped:
            allocation[day] = capacity[day]
            pool -= capacity[day]
            active.remove(day)
    return dict(sorted(allocation.items()))


def _to_session(
    week_start: date,
    weekday: int,
    workout_type: str,
    minutes: float,
    sport: str,
    vdot: float | None,
    ftp: float | None,
) -> ScheduledSession:
    duration_s = float(minutes) * 60.0
    prescription = library.prescribe(
        workout_type, vdot=vdot, target_duration_s=duration_s, sport=sport, ftp=ftp
    )
    return ScheduledSession(
        date=week_start + timedelta(days=weekday),
        sport=sport,
        workout_type=workout_type,
        prescription=prescription,
        target_load=float(prescription["target_load"]),
        target_duration_s=duration_s,
    )


def week_load(week: ScheduledWeek) -> float:
    return sum(session.target_load for session in week.sessions)


def cap_growth(previous_budget: float, wanted: float, ceiling: float) -> float:
    """Bound week-over-week volume growth (ADR-0012 §1); shrinking is unbounded."""
    if previous_budget <= 0:
        return min(wanted, ceiling)
    return min(wanted, previous_budget * C.WEEKLY_VOLUME_GROWTH_CAP, ceiling)


def rest_days(profile: AthleteProfile, week: ScheduledWeek) -> tuple[int, ...]:
    """Weekdays with no session — including days the profile never offered."""
    scheduled = {s.date.weekday() for s in week.sessions}
    return tuple(day for day in range(_WEEK) if day not in scheduled)


def with_budget(week: ScheduledWeek, budget_min: float) -> ScheduledWeek:
    return replace(week, budget_min=budget_min)
