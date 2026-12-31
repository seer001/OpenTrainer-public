"""Adaptation engine — reshape the upcoming menu from the athlete's actual state.

The previous version was four mutually exclusive switches (suppressed / sleep /
overshoot / lagging) with hardcoded multipliers. It could not represent degree
(HRV down a little and down a lot were the same input), could not represent
duration (one bad night and a bad fortnight were the same input), applied today's
state uniformly across a fourteen-day horizon, and left the prescription text
describing the session it had just replaced.

Four things changed, and the evidence decided three of them.

**Continuous, not switched.** Signals contribute to a deficit that sums to a
multiplicative scale. Kiely: a plan is a hypothesis about how an individual will
respond, and the response is the data.

**Decayed across the horizon.** HRV-guided training is supported as a reason to
MODULATE a session, with a small performance advantage and a real reduction in
negative responders (`hrv_guided_meta_2021`). It is not support for rewriting a
session twelve days out. Today's effect is full; by D+3 it is close to nothing.

**A recovery week is NOT called from HRV.** Roete et al. found that power output,
submaximal heart rate, heart-rate recovery, RPE and mood reflected functional
overreaching while VO2max and HRV parameters did NOT. Daily readiness and
multi-week overreaching are different constructs, and HRV is good at exactly one
of them. So a suppressed-readiness streak alone must run twice as long before it
may call a recovery week, and the engine reports which supported markers it could
not compute rather than implying it weighed them.

**The prescription is regenerated.** A session swapped to easy used to keep the
interval structure of the session it replaced — the athlete read
"15min WU + 6x3-5min @I" on a day the engine had decided should be easy.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass
from datetime import date, timedelta

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import distribution, library
from opentrainer.analysis.planning import injury as inj
from opentrainer.analysis.planning import philosophy as ph

_HARD = {"tempo", "cruise", "vo2", "reps", "sweetspot", "threshold", "climb"}
_ZONE_ORDER = ("z1", "z2", "z3")


@dataclass(frozen=True)
class AthleteState:
    day: date
    readiness_band: str
    readiness_score: float
    ctl: float
    atl: float
    tsb: float
    ctl_vs_plan: float  # actual_week/planned_week − 1 (0 = on plan, +0.1 = 10% ahead)
    adherence_7d: float  # 0..1 realized/prescribed load last 7d
    hrv_trend: float  # 7d-rolling HRV slope (z)
    sleep_debt_h: float
    # Roete-supported marker: speed per heartbeat, recent versus baseline, as a
    # z-score. Negative means the same pace is costing more heart rate.
    efficiency_trend: float = 0.0
    # Consecutive days the readiness band has been amber or red. Duration is the
    # thing four mutually exclusive switches could not express.
    days_suppressed: int = 0
    # Which supported overreaching markers this athlete's data can actually
    # produce. Everything absent is reported rather than silently skipped.
    markers_available: tuple[str, ...] = ()


@dataclass(frozen=True)
class Modulation:
    """What one upcoming day is allowed to be, and why."""

    date: date
    days_ahead: int
    scale: float
    max_zone: str
    drivers: tuple[str, ...]


@dataclass(frozen=True)
class WorkoutChange:
    date: date
    action: str  # keep|reduce|swap_easy|rest|progress
    from_type: str
    to_type: str
    reason: str


@dataclass(frozen=True)
class WeekVerdict:
    verdict: str  # "normal" | "recovery_week"
    confidence: str  # "supported" | "unsupported" | "unavailable"
    signals: tuple[str, ...]
    missing_markers: tuple[str, ...]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Adjustment:
    changes: list
    modulations: tuple[Modulation, ...]
    week: WeekVerdict
    rationale: str
    macro_preserved: bool
    evidence_ids: tuple[str, ...]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


@dataclass(frozen=True)
class Balance:
    """Today's deficit and surplus, kept apart because they age differently.

    The deficit comes from acute signals — last night's HRV, this morning's
    readiness, accumulated sleep debt. Those describe today, and HRV is supported
    as a reason to modulate today's session, so the deficit decays across the
    horizon.

    The surplus comes from trends — seven days of adherence, fitness relative to
    plan. A week-long trend does not stop being true three days from now, so the
    surplus does not decay. Decaying both together left the progression path
    effectively dead: a good athlete never got the bump past tomorrow.
    """

    deficit: float
    surplus: float
    drivers: tuple[str, ...]

    def at(self, days_ahead: int) -> float:
        weight = 1.0 if days_ahead <= 0 else math.exp(-days_ahead / C.ADAPT_DECAY_DAYS)
        return _clamp(
            1.0 - self.deficit * weight + self.surplus,
            C.ADAPT_SCALE_MIN,
            C.ADAPT_SCALE_MAX,
        )


def balance(state: AthleteState) -> Balance:
    """Split today's signals into an acute deficit and a trend surplus."""
    if state.readiness_band == "unknown":
        return Balance(0.0, 0.0, ("no_current_recovery_data",))

    deficit = 0.0
    drivers: list[str] = []
    if state.readiness_score < 0:
        magnitude = min(2.5, -state.readiness_score)
        deficit += magnitude * C.ADAPT_W_READINESS
        if magnitude >= 0.5:
            drivers.append("readiness_below_baseline")
    if state.hrv_trend < 0:
        magnitude = min(2.0, -state.hrv_trend)
        deficit += magnitude * C.ADAPT_W_HRV_TREND
        if magnitude >= 0.5:
            drivers.append("hrv_trending_down")
    if state.tsb < C.TSB_FLOOR:
        # Full weight once form is twice as buried as the floor allows.
        depth = _clamp((C.TSB_FLOOR - state.tsb) / abs(C.TSB_FLOOR), 0.0, 1.0)
        deficit += depth * C.ADAPT_W_TSB
        drivers.append("form_below_floor")
    if state.sleep_debt_h > 0:
        share = _clamp(state.sleep_debt_h / C.ADAPT_SLEEP_DEBT_FULL_H, 0.0, 1.0)
        deficit += share * C.ADAPT_W_SLEEP
        if share >= 0.5:
            drivers.append("sleep_debt")

    surplus = 0.0
    if (
        state.readiness_band == "green"
        and state.tsb >= 8.0
        and state.adherence_7d >= 0.9
        and state.ctl_vs_plan >= 0.10
    ):
        surplus = C.ADAPT_SURPLUS_MAX
        drivers.append("running_ahead_and_recovered")

    return Balance(deficit, surplus, tuple(drivers))


def readiness_scale(state: AthleteState) -> tuple[float, tuple[str, ...]]:
    """Today's scale and its drivers. Kept for callers that want one number."""
    split = balance(state)
    return split.at(0), split.drivers


def decay(scale: float, days_ahead: int) -> float:
    """Shrink a scale's deviation from 1.0 as the day recedes.

    Today keeps the whole adjustment; by D+3 roughly a fifth of it survives.
    """
    if days_ahead <= 0:
        return scale
    weight = math.exp(-days_ahead / C.ADAPT_DECAY_DAYS)
    return 1.0 + (scale - 1.0) * weight


def ceiling_for(scale: float) -> str:
    """Intensity ceiling implied by a scale.

    Trimming volume while keeping the VO2 session is not an easier day.
    """
    if scale >= C.ADAPT_CEILING_Z2:
        return "z3"
    if scale >= C.ADAPT_CEILING_Z1:
        return "z2"
    return "z1"


def week_verdict(state: AthleteState) -> WeekVerdict:
    """Whether the week should become a recovery week — deliberately not from HRV.

    A marker the evidence supports may call one on its own. A suppressed-readiness
    streak, which is HRV-weighted, must run twice as long first, and the verdict
    says so.
    """
    missing = tuple(m for m in C.OVERREACHING_MARKERS if m not in state.markers_available)
    supported: list[str] = []
    unsupported: list[str] = []

    if (
        "efficiency_factor" in state.markers_available
        and state.efficiency_trend <= C.ADAPT_EFFICIENCY_DECLINE_Z
    ):
        supported.append("efficiency_declining")
    if state.days_suppressed >= C.ADAPT_SUPPRESSED_DAYS_SUPPORTED:
        unsupported.append(f"readiness_suppressed_{state.days_suppressed}d")
    if state.adherence_7d < 0.6 and state.readiness_band in ("amber", "red"):
        unsupported.append("adherence_collapsed_while_suppressed")

    evidence_ids = ("roete_2021_overreaching_markers", "deload_2024_rct")
    if supported:
        return WeekVerdict(
            "recovery_week", "supported", tuple(supported + unsupported), missing, evidence_ids
        )
    if state.days_suppressed >= C.ADAPT_SUPPRESSED_DAYS_UNSUPPORTED:
        return WeekVerdict(
            "recovery_week", "unsupported", tuple(unsupported), missing, evidence_ids
        )
    if not state.markers_available:
        return WeekVerdict("normal", "unavailable", tuple(unsupported), missing, evidence_ids)
    return WeekVerdict("normal", "supported", tuple(unsupported), missing, evidence_ids)


def _summarize(scale: float, verdict: WeekVerdict, drivers: tuple[str, ...]) -> str:
    """A stable code, not prose. The analysis core does not speak the interface's
    language; naming the decision and leaving the wording to the client is why
    these are codes."""
    if verdict.verdict == "recovery_week":
        return "adaptation_recovery_week"
    if scale <= C.ADAPT_CEILING_Z1:
        return "adaptation_absorb_fatigue"
    if scale < C.ADAPT_CEILING_Z2:
        return "adaptation_cap_intensity"
    if scale > 1.0:
        return "adaptation_allow_progression"
    if "no_current_recovery_data" in drivers:
        return "adaptation_no_recovery_data"
    return "adaptation_on_track"


def adapt_upcoming(
    phase,
    upcoming,
    state,
    horizon_days: int = 14,
    philosophy: ph.Philosophy | None = None,
    constraint: inj.InjuryConstraint | None = None,
) -> Adjustment:
    """Modulate the upcoming menu. Phase boundaries and the race date never move.

    A recovery-week verdict lands on the calendar rather than sitting in a
    report. An adjustment nobody can act on is not an adjustment, and the
    previous engine produced only advisory output.
    """
    school = philosophy or ph.default()
    limit = constraint or inj.UNCONSTRAINED
    split = balance(state)
    scale, drivers = split.at(0), split.drivers
    verdict = week_verdict(state)
    recovery_week_ends = state.day + timedelta(days=7)

    modulations: list[Modulation] = []
    changes: list[WorkoutChange] = []
    for workout in upcoming:
        days_ahead = (workout.date - state.day).days
        if days_ahead < 0 or days_ahead > horizon_days:
            continue
        day_scale = split.at(days_ahead) * limit.budget_scale
        ceiling = ceiling_for(day_scale)
        if _ZONE_ORDER.index(limit.max_zone) < _ZONE_ORDER.index(ceiling):
            # An injury caps intensity regardless of how good today feels.
            ceiling = limit.max_zone
        modulations.append(
            Modulation(workout.date, days_ahead, day_scale, ceiling, drivers)
        )

        workout_type = workout.workout_type
        zone = distribution.zone_of(workout_type)
        action, to_type, reason = "keep", workout_type, "change_on_track"
        in_recovery_week = (
            verdict.verdict == "recovery_week" and workout.date < recovery_week_ends
        )
        if workout_type == "rest":
            pass
        elif limit.suspend_primary_sport:
            action, to_type, reason = "rest", "rest", "change_injury_suspends_sport"
        elif workout_type == "long" and not limit.allow_long:
            action, to_type, reason = "swap_easy", "easy", "change_injury_no_long_session"
        elif in_recovery_week and workout_type in _HARD and school.deload.drop_quality:
            action, to_type, reason = "swap_easy", "easy", "change_recovery_week"
        elif in_recovery_week and workout_type == "long":
            action, reason = "reduce", "change_recovery_week"
        elif zone is not None and _ZONE_ORDER.index(zone) > _ZONE_ORDER.index(ceiling):
            action, to_type, reason = "swap_easy", "easy", "change_above_intensity_ceiling"
        elif day_scale < 1.0 - C.ADAPT_MIN_MEANINGFUL_CHANGE:
            action, reason = "reduce", "change_trim_volume"
        elif day_scale > 1.0 + C.ADAPT_MIN_MEANINGFUL_CHANGE and workout_type not in _HARD:
            action, reason = "progress", "change_modest_progression"
        changes.append(WorkoutChange(workout.date, action, workout_type, to_type, reason))

    upcoming_dates = {w.date for w in upcoming}
    macro_preserved = all(c.date in upcoming_dates for c in changes) and not any(
        c.action == "progress" and c.to_type in _HARD for c in changes
    )
    evidence_ids = (
        "hrv_guided_meta_2021",
        "kiely_2018_periodization",
        *verdict.evidence_ids,
        *limit.evidence_ids,
    )
    return Adjustment(
        changes=changes,
        modulations=tuple(modulations),
        week=verdict,
        rationale=_summarize(scale, verdict, drivers),
        macro_preserved=macro_preserved,
        evidence_ids=evidence_ids,
    )


def apply_adjustment(
    upcoming,
    adjustment,
    *,
    vdot: float | None = None,
    ftp: float | None = None,
    philosophy: ph.Philosophy | None = None,
) -> list:
    """Produce the revised menu, regenerating each changed prescription.

    The old version replaced the type and the load and left the prescription
    describing the session it had just removed, so a day the engine had decided
    should be easy still read "15min WU + 6x3-5min @I".
    """
    by_date = {c.date: c for c in adjustment.changes}
    scales = {m.date: m.scale for m in adjustment.modulations}
    long_scale = (philosophy or ph.default()).deload.long_scale
    out: list = []
    for workout in upcoming:
        change = by_date.get(workout.date)
        if change is None or change.action == "keep" or workout.workout_type == "rest":
            out.append(workout)
            continue
        scale = scales.get(workout.date, 1.0)
        if change.reason == "change_recovery_week":
            # A recovery week is a policy, not the daily readiness multiplier:
            # quality goes, the long session is trimmed by the philosophy's own
            # deload scale (evidence.deload_2024_rct).
            scale = min(scale, long_scale)
        if change.action == "swap_easy":
            new_type = "easy"
            duration = workout.target_duration_s * max(scale, 0.5)
        elif change.action == "rest":
            out.append(
                dataclasses.replace(
                    workout,
                    workout_type="rest",
                    target_load=0.0,
                    target_duration_s=0.0,
                    prescription={"type": "rest", "structure": "rest"},
                )
            )
            continue
        else:  # reduce / progress
            new_type = change.to_type
            duration = workout.target_duration_s * scale
        prescription = library.prescribe(
            new_type, vdot=vdot, target_duration_s=duration, sport=workout.sport, ftp=ftp
        )
        out.append(
            dataclasses.replace(
                workout,
                workout_type=new_type,
                target_duration_s=duration,
                target_load=float(prescription["target_load"]),
                prescription=prescription,
            )
        )
    return out
