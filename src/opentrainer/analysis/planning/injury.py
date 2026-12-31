"""Injury-aware scheduling constraints.

Two separate things live here, and conflating them is the usual mistake.

**A guardrail that always applies.** Frandsen et al. (2025) followed 5205 runners
over 588,071 GPS-recorded sessions and found the strongest signal was not weekly
volume at all: it was a single session exceeding 110% of the longest run in the
previous 30 days (HRR 1.52-2.28). The same dataset computed the acute:chronic
workload ratio and the week-to-week ratio and neither did as well. So the session
cap is not an injury feature — it is a property of every week this engine builds.

**Constraints that apply while something hurts.** These narrow what may be
scheduled. They are deliberately conservative and they are NOT a rehabilitation
programme: this module can stop the engine prescribing into an injury, and that
is all it claims. Every constraint above a niggle carries `clinical_referral`.

Two rules the evidence removed rather than added:

* The 10%-per-week rule failed its only randomised test (Buist et al. 2008): a
  13-week graded programme built on it did not reduce injuries versus a standard
  8-week programme. It is not implemented here.
* The acute:chronic workload ratio is mathematically coupled to its own
  denominator and has no validated threshold (Impellizzeri et al. 2020). It is
  not implemented here either — `planning/load.py` already says so.

What the risk-factor literature does support is unglamorous: previous injury and
training characteristics carry the largest effects, and biomechanical factors
remain inconclusive (Correia et al. 2024, whose own reviews were all low
confidence).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from opentrainer.analysis import constants as C

STATES = ("none", "niggle", "acute", "returning")
TISSUES = ("bone_stress", "tendon", "muscle", "joint", "other")
ZONES = ("z1", "z2", "z3")

# Six stages as a fraction of pre-injury weekly volume. The scoping review this
# rests on (george_2024_return_to_running) supports the SHAPE — graduated, and
# distance progressed ahead of speed — but not these specific fractions, which
# are a convention. RETURN_MAX_ZONE is where "distance before speed" is actually
# encoded: the first three stages allow no intensity at all.
RETURN_STAGES: tuple[float, ...] = (0.30, 0.45, 0.60, 0.75, 0.90, 1.00)
REJOIN_STAGE = 3  # index whose fraction (0.75) is "back to normal training"

# Highest zone permitted at each return stage. Intensity comes back after volume.
RETURN_MAX_ZONE: tuple[str, ...] = ("z1", "z1", "z1", "z2", "z2", "z3")

# Bone stress injury is the one tissue where the conservative default is not
# conservatism for its own sake: low energy availability drives it, healing is
# slow, and running through it fails structurally rather than just hurting.
BONE_STRESS_STAGE_WEEKS = 2  # each stage held twice as long


@dataclass(frozen=True)
class InjuryStatus:
    """What the athlete reported. All fields optional except `state`."""

    state: str = "none"
    tissue: str | None = None
    pain_during: float | None = None  # 0-10 during the last session
    pain_next_day: float | None = None  # 0-10, 24-48 h afterwards
    stage: int = 0  # index into RETURN_STAGES while returning
    pre_injury_weekly_min: float | None = None

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise ValueError(f"unknown injury state {self.state!r}; known: {STATES}")
        if self.tissue is not None and self.tissue not in TISSUES:
            raise ValueError(f"unknown tissue {self.tissue!r}; known: {TISSUES}")


@dataclass(frozen=True)
class InjuryConstraint:
    """What the scheduler may still do. `budget_scale` multiplies the week."""

    budget_scale: float
    max_zone: str
    allow_long: bool
    session_cap_min: float | None
    offload_sport: str | None
    suspend_primary_sport: bool
    clinical_referral: bool
    reasons: tuple[str, ...]
    evidence_ids: tuple[str, ...]

    def permits(self, zone: str | None) -> bool:
        if zone is None:
            return True
        return ZONES.index(zone) <= ZONES.index(self.max_zone)


UNCONSTRAINED = InjuryConstraint(
    budget_scale=1.0,
    max_zone="z3",
    allow_long=True,
    session_cap_min=None,
    offload_sport=None,
    suspend_primary_sport=False,
    clinical_referral=False,
    reasons=(),
    evidence_ids=(),
)


def session_spike_cap(
    longest_recent_min: float | None, factor: float = C.SESSION_SPIKE_FACTOR
) -> float | None:
    """Longest single session this week may be, given the last 30 days.

    Returns None when there is no history to compare against — a cap invented
    from nothing would block a returning athlete's first real session.
    """
    if longest_recent_min is None or longest_recent_min <= 0:
        return None
    return float(longest_recent_min) * factor


def _pain_ok(status: InjuryStatus) -> bool:
    """The 48-hour criterion: a session counts as tolerated only if it did not
    hurt during AND had not flared by the next day."""
    during = status.pain_during if status.pain_during is not None else 0.0
    after = status.pain_next_day if status.pain_next_day is not None else 0.0
    return during <= C.PAIN_TOLERATED_MAX and after <= C.PAIN_TOLERATED_MAX


def advance(status: InjuryStatus) -> InjuryStatus:
    """Move one return stage, forward if the last block was tolerated, back if not.

    Progression is symptom-gated in both directions. A protocol that only moves
    forward is a calendar wearing a rehabilitation costume.
    """
    if status.state != "returning":
        return status
    if _pain_ok(status):
        nxt = status.stage + 1
        if nxt >= len(RETURN_STAGES):
            return replace(status, state="none", stage=0, tissue=None)
        return replace(status, stage=nxt)
    return replace(status, stage=max(0, status.stage - 1))


def constrain(status: InjuryStatus, *, offload_sport: str | None = "cycling") -> InjuryConstraint:
    """Translate a reported injury state into scheduling limits."""
    if status.state == "none":
        return UNCONSTRAINED

    if status.state == "niggle":
        # Something is complaining but tolerable. Keep training, stop climbing,
        # and take the top zone away — hard sessions are where a niggle becomes
        # an injury, and training characteristics carry the largest risk effects.
        return InjuryConstraint(
            budget_scale=1.0,
            max_zone="z2",
            allow_long=True,
            session_cap_min=None,
            offload_sport=None,
            suspend_primary_sport=False,
            clinical_referral=False,
            reasons=("hold_volume", "no_high_intensity"),
            evidence_ids=("correia_2024_rri_umbrella", "frandsen_2025_session_spike"),
        )

    if status.state == "acute":
        # Do not schedule the sport that hurts. Cross-training earns its place
        # here and only here: the meta-analysis found it does not build running
        # performance, but maintaining aerobic work at lower orthopaedic load is
        # exactly what an injured athlete needs.
        bone = status.tissue == "bone_stress"
        return InjuryConstraint(
            budget_scale=0.0 if bone else C.INJURY_ACUTE_BUDGET_SCALE,
            max_zone="z1",
            allow_long=False,
            session_cap_min=None,
            offload_sport=None if bone else offload_sport,
            suspend_primary_sport=True,
            clinical_referral=True,
            reasons=(
                (
                    "suspend_primary_sport",
                    "bone_stress_needs_diagnosis",
                    "screen_energy_availability",
                )
                if bone
                else ("suspend_primary_sport", "offload_to_cross_training")
            ),
            evidence_ids=(
                ("mountjoy_2023_reds", "correia_2024_rri_umbrella")
                if bone
                else ("crosstraining_run_bike_meta", "correia_2024_rri_umbrella")
            ),
        )

    # returning
    stage = max(0, min(status.stage, len(RETURN_STAGES) - 1))
    fraction = RETURN_STAGES[stage]
    cap = None
    if status.pre_injury_weekly_min:
        # A single session may not exceed the whole stage's weekly allowance;
        # returning athletes are exactly who a spike hurts most.
        cap = status.pre_injury_weekly_min * fraction * C.RETURN_SESSION_SHARE
    reasons = [f"return_stage_{stage + 1}_of_{len(RETURN_STAGES)}"]
    if stage < REJOIN_STAGE:
        reasons.append("below_normal_training_volume")
    if status.tissue == "bone_stress":
        reasons.append("hold_each_stage_longer")
    return InjuryConstraint(
        budget_scale=fraction,
        max_zone=RETURN_MAX_ZONE[stage],
        allow_long=stage >= REJOIN_STAGE,
        session_cap_min=cap,
        offload_sport=offload_sport if stage < REJOIN_STAGE else None,
        suspend_primary_sport=False,
        clinical_referral=status.tissue == "bone_stress",
        reasons=tuple(reasons),
        evidence_ids=(
            "george_2024_return_to_running",
            "frandsen_2025_session_spike",
            "crosstraining_run_bike_meta",
        ),
    )


def stage_weeks(status: InjuryStatus) -> int:
    """How long one return stage should be held before re-testing."""
    return BONE_STRESS_STAGE_WEEKS if status.tissue == "bone_stress" else 1
