"""Periodization generator (AHP layers L2/L3).

Phase structure lives here. What a week actually looks like moved to
`schedule.py` under ADR-0012: the load-driven `weekly_microcycle` collapsed to a
constant whenever the athlete's time budget was small, which is exactly the
athlete this application is for. `weekly_microcycle` and `weekly_load_targets`
remain because `Phase.target_weekly_load` is still reported, but they no longer
decide what gets scheduled.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import demand, library, residual, schedule
from opentrainer.analysis.planning import philosophy as ph
from opentrainer.analysis.planning.profile import AthleteProfile, DayCapacity

PEAK_WEEKS = 3
BUILD_BLOCK_WEEKS = 3
DAYS_PER_WEEK = 7  # CTL is a daily-average load; a week's volume ≈ CTL × 7
TAPER_WEEKS = {
    "3k": 1,
    "5k": 1,
    "10k": 1,
    "hm": 2,
    "marathon": 3,
    "trail_short": 1,
    "trail_long": 3,
    "ftp": 1,
    "long": 2,
    "criterium": 1,
    "climb": 2,
}


@dataclass(frozen=True)
class Phase:
    phase_type: str
    ability_focus: str | None
    start_date: date
    end_date: date
    weeks: int
    intensity_dist: dict
    target_weekly_load: float


def _mode_build_phases(
    discipline: str, event_type: str, mode: str, block_w: int
) -> list[tuple[str | None, int]]:
    """Build-phase list (ability_focus, weeks) by periodization mode.

    traditional → one undifferentiated build; hybrid → top-2 residual-ordered single-ability
    blocks; block → top-3 concentrated residual-ordered blocks (more build, less base).
    """
    prof = demand.demand_profile(discipline, event_type)
    ranked = [a for a, _ in sorted(prof.items(), key=lambda kv: kv[1], reverse=True)]
    if mode == "traditional":
        return [(None, block_w * 2)]
    n = 3 if mode == "block" else 2
    return [(a, block_w) for a in residual.realization_order(ranked[:n])]


def plan_phases(event_type, start_date, race_date, discipline="road_run", mode="hybrid"):
    warnings: list[str] = []
    total_weeks = max(1, round((race_date - start_date).days / 7))
    taper_w = TAPER_WEEKS.get(event_type, 2)
    peak_w = PEAK_WEEKS
    base_min = C.PHASE_MIN_WEEKS.get(event_type, 8)
    build_phases = _mode_build_phases(discipline, event_type, mode, BUILD_BLOCK_WEEKS)

    def base_weeks() -> int:
        return total_weeks - taper_w - peak_w - sum(w for _, w in build_phases)

    base_w = base_weeks()
    if base_w < base_min:
        warnings.append(
            f"only {total_weeks} wk to race; phases compressed below the "
            f"{base_min}-wk base minimum for {event_type}"
        )
        while base_weeks() < 1 and any(w > 1 for _, w in build_phases):
            i = max(range(len(build_phases)), key=lambda j: build_phases[j][1])
            build_phases[i] = (build_phases[i][0], build_phases[i][1] - 1)
        if base_weeks() < 1:
            peak_w = max(1, peak_w - 1)
        base_w = max(1, base_weeks())

    phases: list[Phase] = []
    cur = start_date

    def add(ptype, weeks, focus, dist_key):
        nonlocal cur
        end = cur + timedelta(weeks=weeks)
        phases.append(
            Phase(ptype, focus, cur, end, weeks, dict(C.TID_PHASE_TARGETS[dist_key]), 0.0)
        )
        cur = end

    add("base", base_w, None, "base")
    for ability, w in build_phases:
        add("build", w, ability, "build")
    add("peak", peak_w, None, "peak")
    add("taper", taper_w, None, "peak")
    last = phases[-1]
    phases[-1] = Phase(
        last.phase_type,
        last.ability_focus,
        last.start_date,
        race_date,
        last.weeks,
        last.intensity_dist,
        last.target_weekly_load,
    )
    return phases, warnings


def weekly_load_targets(phases, current_ctl: float) -> list[float]:
    """One target per plan week; ramp <= cap through base/build (4th week deload),
    hold in peak, drop in taper."""
    cap = 1.0 + C.CTL_RAMP_CAP_PCT * 7 / 100.0
    out: list[float] = []
    # Weekly TRIMP-equivalent target: CTL is a ~42-day daily average, so a week's
    # total load to hold fitness is ≈ CTL × 7 (not 1× — that under-sized weeks ~7×).
    load = max(1.0, current_ctl) * DAYS_PER_WEEK
    wk = 0
    for phase in phases:
        for _ in range(phase.weeks):
            if phase.phase_type in ("base", "build"):
                if (wk + 1) % 4 == 0:
                    out.append(load * 0.55)  # deload dip; progressive baseline unchanged
                else:
                    load = load * cap
                    out.append(load)
            elif phase.phase_type == "peak":
                out.append(load)
            else:
                load = load * 0.6
                out.append(load)
            wk += 1
    return out


@dataclass(frozen=True)
class Workout:
    date: date
    sport: str
    workout_type: str
    prescription: dict
    target_load: float
    target_duration_s: float


@dataclass(frozen=True)
class PlanDraft:
    discipline: str
    event_type: str
    start_date: date
    race_date: date
    periodization_mode: str
    weekly_hours: float
    phases: list
    workouts: list
    warnings: list
    # One row per plan week: budget, what was scheduled, and whether the week met
    # its own intensity target. A plan that quietly missed its distribution used
    # to be indistinguishable from one that hit it.
    weeks: tuple = ()
    philosophy_id: str = ph.DEFAULT_ID


@dataclass(frozen=True)
class PlanWeek:
    index: int
    week_start: date
    phase_type: str
    week_kind: str
    budget_min: float
    scheduled_min: float
    load: float
    distribution: dict
    distribution_target: dict
    within_tolerance: bool
    warnings: tuple


# Quality workout chosen per phase. Build blocks always yield a genuine quality
# session (an aerobic-focus block uses tempo as its aerobic-support quality).
_BUILD_QUALITY = {
    "threshold": "tempo",
    "vo2max": "vo2",
    "anaerobic": "reps",
    "neuromuscular": "reps",
    "aerobic_endurance": "tempo",
    "durability": "tempo",
}
_SPORT = {"road_run": "running", "trail": "trail_running", "cycling": "cycling"}
_BIKE_QUALITY = {
    "threshold": "threshold",
    "vo2max": "vo2",
    "anaerobic": "vo2",
    "neuromuscular": "vo2",
    "aerobic_endurance": "sweetspot",
    "durability": "sweetspot",
}


def _quality_type(phase, sport: str = "running") -> str:
    if sport == "cycling":
        if phase.phase_type == "base":
            return "sweetspot"
        if phase.phase_type == "peak":
            return "vo2"
        return _BIKE_QUALITY.get(phase.ability_focus or "threshold", "threshold")
    if phase.phase_type == "base":
        return "tempo"
    if phase.phase_type == "peak":
        return "vo2"
    return _BUILD_QUALITY.get(phase.ability_focus or "threshold", "tempo")


def weekly_microcycle(
    phase,
    week_index,
    vdot,
    weekly_hours,
    target_load,
    *,
    sport: str = "running",
    ftp: float | None = None,
):
    """One week sized to the CTL-derived `target_load` (load-driven); `weekly_hours` is an upper
    bound. Load is split by intensity weights, durations derived from load, then the whole week is
    scaled down if it would exceed the time budget."""
    week_start = phase.start_date + timedelta(weeks=week_index)
    k = 3 if phase.phase_type == "peak" else 2
    quality_days = {1, 3} if k == 2 else {1, 3, 5}
    qtype = _quality_type(phase, sport)
    long_w, quality_w = 0.30, 0.18
    easy_idx = [d for d in range(1, 6) if d not in quality_days]
    easy_w = max(0.0, 1.0 - long_w - quality_w * k) / len(easy_idx) if easy_idx else 0.0

    plan = []  # (day_index, workout_type, load)
    for d in range(7):
        if d == 6:
            wt, w = "long", long_w
        elif d in quality_days:
            wt, w = qtype, quality_w
        elif d == 0:
            wt, w = "rest", 0.0
        else:
            wt, w = "easy", easy_w
        plan.append((d, wt, target_load * w))

    types = {d: wt for d, wt, _ in plan}
    durs = {d: library.duration_for_load(wt, load) for d, wt, load in plan}
    cap = weekly_hours * 3600.0

    # 1. Scale the whole week down to the time budget if the load-driven volume overshoots.
    total = sum(durs.values())
    if total > cap > 0:
        scale = cap / total
        durs = {d: s * scale for d, s in durs.items()}
    # 2. Floor every non-rest session — no junk-short 8-min "easy" runs.
    for d, wt in types.items():
        if wt != "rest":
            durs[d] = max(durs[d], library.min_duration_s(wt))

    # 3. If the floored week now busts the budget, cut FREQUENCY (drop easy/recovery
    #    days to rest, shortest first) — never the long run or a quality session.
    def _droppable(d: int) -> bool:
        return types[d] in ("easy", "recovery") and durs[d] > 0

    while cap > 0 and sum(durs.values()) > cap and any(_droppable(d) for d in types):
        victim = min((d for d in types if _droppable(d)), key=lambda d: durs[d])
        types[victim], durs[victim] = "rest", 0.0

    out = []
    for d in range(7):
        wt, dur = types[d], durs[d]
        day = week_start + timedelta(days=d)
        presc = library.prescribe(wt, vdot=vdot, target_duration_s=dur, sport=sport, ftp=ftp)
        out.append(Workout(day, sport, wt, presc, presc["target_load"], dur))
    return out


def apply_b_races(workouts, b_races, taper_days: int = 2, recover_days: int = 2):
    """Insert tune-up B-races: race day → `race`, the days just before → easy (freshen),
    the days just after → recovery. Dates/count and everything else are unchanged
    (macro invariant). B-races outside the workout span are ignored."""
    if not b_races:
        return workouts
    bset = set(b_races)
    out = []
    for w in workouts:
        dd = w.date
        if dd in bset:
            out.append(
                replace(
                    w,
                    workout_type="race",
                    prescription={"type": "race", "structure": "B-race / tune-up"},
                    target_load=max(w.target_load, 80.0),
                )
            )
        elif any(0 < (b - dd).days <= taper_days for b in b_races) and w.workout_type != "rest":
            presc = {**(w.prescription or {}), "note": "pre B-race freshen"}
            out.append(
                replace(w, workout_type="easy", prescription=presc, target_load=w.target_load * 0.5)
            )
        elif any(0 < (dd - b).days <= recover_days for b in b_races) and w.workout_type != "rest":
            presc = {**(w.prescription or {}), "note": "post B-race recovery"}
            out.append(
                replace(
                    w, workout_type="recovery", prescription=presc, target_load=w.target_load * 0.4
                )
            )
        else:
            out.append(w)
    return out


def profile_from_hours(weekly_hours: float, sport: str = "running") -> AthleteProfile:
    """A trainable-time profile for callers that only know a weekly hour budget.

    The seed pattern is deliberately generic. It exists so an athlete with no
    history still gets a plan, and so every existing caller keeps working — not
    as a substitute for `profile.infer_profile`, which reads when this athlete
    actually trains.

    A stated weekly-hours figure is a CEILING. Treating it as a baseline to grow
    from produced a 15-hour athlete a 22-hour week by week six: headroom they
    never claimed. The plan opens below the figure and grows into it.
    """
    minutes = max(0.0, float(weekly_hours) * 60.0)
    shares = dict(C.PROFILE_DEFAULT_DAYS)
    total_share = sum(shares.values()) or 1.0
    days = tuple(
        DayCapacity(
            weekday=wd,
            # Per-day headroom so a long day can exist; the WEEK is still capped.
            capacity_min=minutes * share / total_share * 1.6,
            frequency=1.0,
        )
        for wd, share in sorted(shares.items())
    )
    return AthleteProfile(
        days=days,
        long_day=C.PROFILE_DEFAULT_LONG_DAY,
        baseline_weekly_min=minutes * C.PROFILE_SEED_OPENING_SHARE,
        ceiling_weekly_min=minutes,
        session_floor_min=C.PROFILE_SESSION_FLOOR_MIN,
        source="default",
        observed_weeks=0,
    )


def _week_plan(phases: list[Phase]) -> list[tuple[int, Phase, int]]:
    """Flatten phases into (plan_week_index, phase, week_within_phase)."""
    out: list[tuple[int, Phase, int]] = []
    index = 0
    for phase in phases:
        for within in range(phase.weeks):
            out.append((index, phase, within))
            index += 1
    return out


def build_plan(
    discipline: str,
    event_type: str,
    start_date: date,
    race_date: date,
    vdot: float,
    current_ctl: float,
    weekly_hours: float,
    ftp: float | None = None,
    mode: str = "hybrid",
    b_races: list[date] | None = None,
    profile: AthleteProfile | None = None,
    philosophy: ph.Philosophy | None = None,
    recovery_weeks: frozenset[int] | None = None,
) -> PlanDraft:
    """Build a plan by scheduling weeks inside the athlete's trainable time.

    `profile` is how much time this athlete actually has and when. Callers that
    only know a weekly hour figure get a seed profile derived from it, which
    keeps the old signature working — but a caller with history should pass
    `profile.infer_profile`, because the seed pattern is nobody's real week.

    `recovery_weeks` names plan-week indices that must open as recovery weeks
    regardless of the deload cadence. It exists so a plan built for an athlete
    who is fatigued today does not open with a hard block — the reactive half of
    a hybrid deload policy, which is what the evidence supports over a pure
    calendar (`evidence.deload_2024_rct`).
    """
    forced = recovery_weeks or frozenset()
    sport = _SPORT.get(discipline, "running")
    school = philosophy or ph.default()
    athlete = profile or profile_from_hours(weekly_hours, sport)
    phases, warnings = plan_phases(event_type, start_date, race_date, discipline, mode)
    targets = weekly_load_targets(phases, current_ctl)
    sized_phases = []
    wk0 = 0
    for phase in phases:
        seg = targets[wk0 : wk0 + phase.weeks]
        sized_phases.append(
            replace(phase, target_weekly_load=(sum(seg) / len(seg) if seg else 0.0))
        )
        wk0 += phase.weeks
    phases = sized_phases

    schedule_rows = _week_plan(phases)
    taper_total = sum(1 for _, phase, _ in schedule_rows if phase.phase_type == "taper")
    workouts: list = []
    weeks: list[PlanWeek] = []
    budget = athlete.baseline_weekly_min
    for index, phase, within in schedule_rows:
        taper_left = None
        if phase.phase_type == "taper":
            taper_left = phase.weeks - within
        policy = schedule.policy_for(
            phase.phase_type,
            week_index=index,
            ability_focus=phase.ability_focus,
            sport=sport,
            taper_weeks_remaining=taper_left,
            philosophy=school,
            force_deload=index in forced,
        )
        if taper_left is not None:
            week_budget = budget * schedule.taper_scale(taper_left, taper_total, school)
        elif policy.week_kind == "deload":
            # Composition carries most of a deload — the quality work goes and the
            # long session is trimmed — but a recovery week that is also the
            # longest week of the block reads wrong on a calendar, so volume eases
            # too. The progression baseline is untouched.
            week_budget = budget * school.deload.volume_scale
        else:
            if index > 0:
                # Week one IS the baseline. Growing before the first week starts
                # the plan above the figure the athlete gave.
                budget = schedule.cap_growth(
                    budget, budget * C.WEEKLY_VOLUME_GROWTH_CAP, athlete.ceiling_weekly_min
                )
            week_budget = budget
        week_start = phase.start_date + timedelta(weeks=within)
        built = schedule.build_week(
            athlete, policy, week_budget, week_start, vdot=vdot, sport=sport, ftp=ftp
        )
        workouts.extend(
            Workout(
                session.date,
                session.sport,
                session.workout_type,
                session.prescription,
                session.target_load,
                session.target_duration_s,
            )
            for session in built.sessions
        )
        weeks.append(
            PlanWeek(
                index=index,
                week_start=week_start,
                phase_type=phase.phase_type,
                week_kind=policy.week_kind,
                budget_min=built.budget_min,
                scheduled_min=built.scheduled_min,
                load=schedule.week_load(built),
                distribution=dict(built.check.actual),
                distribution_target=dict(built.check.target),
                within_tolerance=built.check.within_tolerance,
                warnings=built.warnings,
            )
        )
    normal_weeks = [w for w in weeks if w.week_kind == "normal"]
    plateau = next(
        (
            w.index + 1
            for w in normal_weeks
            if w.budget_min >= athlete.ceiling_weekly_min - 1e-6
        ),
        None,
    )
    if plateau is not None and plateau < len(weeks) - 2:
        warnings.append(
            f"weekly volume reaches the available-time ceiling at week {plateau} of "
            f"{len(weeks)}; from there progression is intensity distribution and "
            "session type, not more hours"
        )
    missed = [w.index + 1 for w in weeks if not w.within_tolerance]
    if missed:
        warnings.append(
            f"{len(missed)} week(s) could not meet their intensity target inside the "
            f"available time: {missed[:6]}"
        )
    if b_races:
        workouts = apply_b_races(workouts, b_races)
    workouts = [w for w in workouts if w.date <= race_date]
    if any(w.date == race_date for w in workouts):
        workouts = [
            replace(
                w,
                workout_type="race",
                prescription={**(w.prescription or {}), "type": "race", "structure": "A-race"},
                target_load=max(w.target_load, 80.0),
            )
            if w.date == race_date
            else w
            for w in workouts
        ]
    else:
        race_presc: dict = {"type": "race", "structure": "A-race"}
        if sport == "cycling" and ftp is not None:
            race_presc["target_watts"] = ftp
        workouts.append(Workout(race_date, sport, "race", race_presc, 80.0, 0.0))
    workouts.sort(key=lambda w: w.date)
    return PlanDraft(
        discipline,
        event_type,
        start_date,
        race_date,
        mode,
        weekly_hours,
        phases,
        workouts,
        warnings,
        weeks=tuple(weeks),
        philosophy_id=school.id,
    )
