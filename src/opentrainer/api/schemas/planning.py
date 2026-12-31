"""Typed Planning API contracts.

The planning equations remain in :mod:`opentrainer.analysis.planning`; this
module only describes the transport boundary used by React and other clients.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# A field named `date` shadows the type inside a model body, so an annotation
# like `date | None` evaluates to `None | None`. Annotate optional date fields
# with this alias instead.
_Date = date

PlanStatus = Literal["draft", "active", "archived"]
Discipline = Literal["road_run", "trail", "cycling"]
PeriodizationMode = Literal["hybrid", "traditional", "block"]
ReadinessBand = Literal["green", "amber", "red", "unknown"]

EVENTS: dict[str, frozenset[str]] = {
    "road_run": frozenset({"3k", "5k", "10k", "hm", "marathon"}),
    "trail": frozenset({"trail_short", "trail_long"}),
    "cycling": frozenset({"ftp", "long", "criterium", "climb"}),
}


class PlanningFitnessOverrides(BaseModel):
    """Explicit fitness inputs for deterministic preview/testing.

    Omitted values are derived by the Python Analysis Core from local data.
    """

    model_config = ConfigDict(extra="forbid")

    vdot: float | None = Field(default=None, gt=0, le=100)
    current_ctl: float | None = Field(default=None, ge=0)
    ftp: float | None = Field(default=None, gt=0)
    weight_kg: float | None = Field(default=None, gt=0)
    longest_ride_km: float | None = Field(default=None, gt=0)


class PlanningDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    discipline: Discipline
    event_type: str = Field(min_length=1, max_length=32)
    start_date: date
    race_date: date
    weekly_hours: float = Field(default=6.0, ge=3.0, le=20.0)
    periodization_mode: PeriodizationMode = "hybrid"
    target_value: float | None = Field(default=None, gt=0)
    b_races: list[date] = Field(default_factory=list, max_length=12)
    fitness: PlanningFitnessOverrides = Field(default_factory=PlanningFitnessOverrides)

    @model_validator(mode="after")
    def validate_plan_dates_and_event(self) -> PlanningDraftRequest:
        if self.event_type not in EVENTS[self.discipline]:
            raise ValueError(f"event_type {self.event_type!r} is not valid for {self.discipline}")
        if self.race_date <= self.start_date:
            raise ValueError("race_date must be after start_date")
        invalid_b_races = sorted(
            item for item in set(self.b_races) if item < self.start_date or item >= self.race_date
        )
        if invalid_b_races:
            raise ValueError("B-races must be on or after start_date and before race_date")
        self.b_races = sorted(set(self.b_races))
        return self


class PlanningMatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activity_id: int | None = Field(default=None, ge=1)
    confirmed: bool = False


class PlanningPlanSummary(BaseModel):
    id: int
    created_at: str
    status: PlanStatus
    discipline: str | None = None
    event_type: str | None = None
    race_date: date
    is_active: bool


class PlanningPlansResponse(BaseModel):
    items: list[PlanningPlanSummary]
    page: int
    page_size: int
    total: int
    active_plan_id: int | None


class PlanningGoal(BaseModel):
    id: int | None = None
    discipline: str
    event_type: str
    target_date: date
    target_value: float | None = None
    goal_kind: str
    label: str


class PlanningPlan(BaseModel):
    id: int | None = None
    goal_id: int | None = None
    created_at: str | None = None
    model: str = "ahp"
    periodization_mode: str
    start_date: date
    race_date: date
    weekly_hours: float | None = None
    status: PlanStatus
    discipline: str
    event_type: str
    target_value: float | None = None


class PlanningPhase(BaseModel):
    id: int | None = None
    plan_id: int | None = None
    phase_index: int
    phase_type: str
    ability_focus: str | None = None
    start_date: date
    end_date: date
    weeks: int = Field(ge=1)
    target_weekly_load: float | None = None
    intensity_distribution: dict[str, float] = Field(default_factory=dict)
    notes: str | None = None


class PlanningWorkoutPrescription(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str | None = Field(default=None, exclude_if=lambda value: value is None)
    # Legacy plans stored a named effort (for example ``"threshold"``) under
    # ``pace`` before numeric seconds-per-kilometre targets were introduced.
    # Keep that value explicit in the DTO so old plans remain readable without
    # reopening the transport contract to arbitrary keys.
    pace: str | None = Field(default=None, exclude_if=lambda value: value is None)
    target_duration_s: float | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    pace_s_per_km: float | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    structure: str | None = Field(default=None, exclude_if=lambda value: value is None)
    warmup_min: float | None = Field(default=None, exclude_if=lambda value: value is None)
    cooldown_min: float | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reps: int | None = Field(default=None, exclude_if=lambda value: value is None)
    # A phase can owe less high-intensity time than a standalone session needs,
    # and the scheduler delivers that remainder as strides on an easy run rather
    # than dropping it (`library.add_strides`). The transport contract forbids
    # extra keys, so a session that carries them has to declare them here.
    strides_min: float | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    strides_reps: int | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    target_load: float | None = Field(default=None, exclude_if=lambda value: value is None)
    target_watts: float | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    pct_ftp: float | None = Field(default=None, exclude_if=lambda value: value is None)
    target_vert_m: float | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    note: str | None = Field(default=None, exclude_if=lambda value: value is None)


class PlanningWorkout(BaseModel):
    workout_id: int | None = None
    plan_id: int | None = None
    date: date
    sport: str
    workout_type: str
    prescription: PlanningWorkoutPrescription = Field(
        default_factory=PlanningWorkoutPrescription
    )
    target_load: float | None = None
    target_duration_s: float | None = None
    status: str = "planned"
    notes: str | None = None
    # True when this row is an accepted adjustment rather than what the plan
    # originally prescribed. Serving an override silently would make the two
    # indistinguishable.
    adjusted: bool = False
    adjustment_reason: str | None = None


class PlanningFeasibility(BaseModel):
    state: Literal["current", "missing", "not_requested"]
    reason: str | None = None
    metric: str | None = None
    current: float | None = None
    required: float | None = None
    gap: float | None = None
    feasible_gain: float | None = None
    weeks: float | None = None
    confidence: float | None = None
    band: str | None = None
    predicted_now_s: float | None = None
    note: str | None = None


class PlanningReadinessResponse(BaseModel):
    as_of: date
    band: ReadinessBand
    score: float | None
    components: dict[str, float]
    drivers: list[str]
    state: Literal["current", "missing"]
    reason: str | None = None


class PlanningPreviewResponse(BaseModel):
    plan: PlanningPlan
    goal: PlanningGoal
    phases: list[PlanningPhase]
    workouts: list[PlanningWorkout]
    menu: list[PlanningWorkout]
    warnings: list[str]
    feasibility: PlanningFeasibility
    readiness: PlanningReadinessResponse
    algorithm: str


class PlanningPlanDetailResponse(BaseModel):
    plan: PlanningPlan
    goal: PlanningGoal
    phases: list[PlanningPhase]
    workouts: list[PlanningWorkout]


class PlanningPlanMutationResponse(BaseModel):
    plan_id: int
    status: PlanStatus | Literal["deleted"]
    previous_active_plan_id: int | None = None


class PlanningPlannedWorkout(PlanningWorkout):
    workout_id: int
    plan_id: int


class PlanningCompletedActivity(BaseModel):
    activity_id: int
    date: date
    sport: str
    distance_m: float | None = None
    duration_s: float | None = None
    load: float | None = None


class PlanningMatch(BaseModel):
    workout_id: int
    activity_id: int | None
    confidence: float | None
    confirmed: bool
    reason: str | None = None


class PlanningCalendarDay(BaseModel):
    date: date
    planned: list[PlanningPlannedWorkout]
    completed: list[PlanningCompletedActivity]
    matches: list[PlanningMatch]


class PlanningCalendarResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: date = Field(alias="from")
    to: date
    days: list[PlanningCalendarDay]


class PlanningMenuResponse(BaseModel):
    plan_id: int
    as_of: date
    days: int
    current_phase: PlanningPhase | None
    items: list[PlanningWorkout]


class PlanningAdaptationState(BaseModel):
    readiness_band: ReadinessBand
    readiness_score: float | None
    ctl: float
    atl: float
    tsb: float
    ctl_vs_plan: float
    adherence_7d: float
    hrv_trend: float
    sleep_debt_h: float
    efficiency_trend: float = 0.0
    days_suppressed: int = 0
    # Which supported overreaching markers this athlete's data can produce.
    markers_available: list[str] = Field(default_factory=list)


class PlanningModulation(BaseModel):
    """What one upcoming day is allowed to be, and why."""

    date: date
    days_ahead: int
    scale: float
    max_zone: str
    drivers: list[str] = Field(default_factory=list)


class PlanningWeekVerdict(BaseModel):
    """Whether the week should become a recovery week, and how well founded it is.

    `confidence` is not decoration: HRV does not reflect functional overreaching,
    so a verdict resting only on a readiness streak says `unsupported`, and
    `missing_markers` names what could not be computed.
    """

    verdict: Literal["normal", "recovery_week"]
    confidence: Literal["supported", "unsupported", "unavailable"]
    signals: list[str] = Field(default_factory=list)
    missing_markers: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class PlanningWorkoutChange(BaseModel):
    date: date
    action: str
    from_type: str
    to_type: str
    reason: str


class PlanningAdaptationResponse(BaseModel):
    plan_id: int
    as_of: date
    state: Literal["current", "missing"]
    reason: str | None = None
    athlete_state: PlanningAdaptationState | None = None
    rationale: str | None = None
    macro_preserved: bool | None = None
    changes: list[PlanningWorkoutChange] = Field(default_factory=list)
    modulations: list[PlanningModulation] = Field(default_factory=list)
    week: PlanningWeekVerdict | None = None
    # Days whose adjustment the athlete has already accepted.
    accepted_dates: list[date] = Field(default_factory=list)
    injury: InjuryConstraintResponse | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    revised_menu: list[PlanningWorkout] = Field(default_factory=list)


class PlanningAdaptationAcceptResponse(BaseModel):
    plan_id: int
    as_of: date
    accepted: int = Field(ge=0)
    rationale: str | None = None
    week: PlanningWeekVerdict | None = None


class PlanningAdaptationClearResponse(BaseModel):
    plan_id: int
    cleared: int = Field(ge=0)


class InjuryReportRequest(BaseModel):
    """What the athlete reported. Everything except the state is optional —
    someone reporting a niggle should not have to name a tissue to be heard."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    state: Literal["none", "niggle", "acute", "returning"]
    date: _Date | None = None
    plan_id: int | None = None
    tissue: Literal["bone_stress", "tendon", "muscle", "joint", "other"] | None = None
    site: str | None = Field(default=None, max_length=80)
    # 0-10, as the athlete reported it. The threshold that counts as tolerated is
    # a convention from return-to-running practice, not a finding.
    pain_during: float | None = Field(default=None, ge=0, le=10)
    pain_next_day: float | None = Field(default=None, ge=0, le=10)
    stage: int = Field(default=0, ge=0, le=10)
    pre_injury_weekly_min: float | None = Field(default=None, ge=0, le=3000)
    note: str | None = Field(default=None, max_length=500)


class InjuryConstraintResponse(BaseModel):
    """What the scheduler may still do, and whether a clinician should be involved."""

    budget_scale: float
    max_zone: str
    allow_long: bool
    suspend_primary_sport: bool
    offload_sport: str | None = None
    clinical_referral: bool
    reasons: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class InjuryReportResponse(BaseModel):
    id: int
    date: date
    state: str
    tissue: str | None = None
    site: str | None = None
    pain_during: float | None = None
    pain_next_day: float | None = None
    stage: int
    note: str | None = None


class InjuryStatusResponse(BaseModel):
    current: InjuryReportResponse | None = None
    constraint: InjuryConstraintResponse
    # How many stages the return protocol has, so a client can show progress
    # without duplicating the protocol.
    return_stages: int
    history: list[InjuryReportResponse] = Field(default_factory=list)


class PlanningAdherenceWeek(BaseModel):
    week_start: date
    prescribed_load: float
    actual_load: float
    ratio: float | None


class PlanningAdherenceResponse(BaseModel):
    plan_id: int
    as_of: date
    overall: float
    weeks: list[PlanningAdherenceWeek]


class PlanningHistoryItem(BaseModel):
    date: date
    prescribed_load: float | None
    actual_load: float | None
    match_score: float | None
    readiness_band: str | None


class PlanningHistoryResponse(BaseModel):
    plan_id: int
    items: list[PlanningHistoryItem]


class PlanningMatchResponse(BaseModel):
    workout_id: int
    activity_id: int | None
    confirmed: bool
    confidence: float | None


RoutineSport = Literal["running", "trail_running", "cycling"]


class RoutineWeek(BaseModel):
    """One calendar week of the routine, and whether it kept its own contract."""

    week_start: date
    week_kind: Literal["normal", "deload"]
    progression_step: int
    budget_min: float
    scheduled_min: float
    load: float
    distribution: dict[str, float]
    distribution_target: dict[str, float]
    within_tolerance: bool
    warnings: list[str] = Field(default_factory=list)


class RoutineProgression(BaseModel):
    """Where this week sits in the build cycle, and what may hold it back."""

    anchor_min: float
    # "realized" when the anchor came from training that happened, "returning"
    # when recent training collapsed and the restart floor applied, "baseline"
    # when there was not enough history and the inferred profile stood in.
    anchor_source: Literal["realized", "returning", "baseline"]
    growth_cap: float
    growth_blocked: list[str] = Field(default_factory=list)
    week_kind: Literal["normal", "deload"] | None = None
    progression_step: int | None = None
    baseline_weekly_min: float
    ceiling_weekly_min: float
    profile_source: str


class RoutineAdaptation(BaseModel):
    state: Literal["current", "missing"]
    reason: str | None = None
    rationale: str
    week: PlanningWeekVerdict
    evidence_ids: list[str] = Field(default_factory=list)


class RoutineWorkout(PlanningWorkout):
    """A routine session, plus whether the athlete committed to it."""

    routine_workout_id: int | None = None
    adopted: bool = False
    completion: float | None = None


class RoutineMenuResponse(BaseModel):
    as_of: date
    days: int
    sport: RoutineSport
    # "detected" from recent training, or "requested" by the caller.
    sport_source: Literal["detected", "requested"]
    sport_shares: dict[str, float]
    # How many weeks those shares were measured over. Usually the anchor window;
    # the longer profile window only when the recent one held no training.
    sport_window_weeks: int
    philosophy_id: str
    algorithm: str
    progression: RoutineProgression
    weeks: list[RoutineWeek]
    distribution: dict[str, float]
    distribution_target: dict[str, float]
    warnings: list[str] = Field(default_factory=list)
    items: list[RoutineWorkout]
    readiness: PlanningReadinessResponse
    athlete_state: PlanningAdaptationState
    adaptation: RoutineAdaptation
    injury: InjuryConstraintResponse


class RoutineAdoptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: _Date
    days: int = Field(default=14, ge=1, le=28)


class RoutineMatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    activity_id: int | None = None
    confirmed: bool = True


class RoutineSessionResponse(BaseModel):
    """An adopted session and how much of it was actually done."""

    routine_workout_id: int
    date: date
    sport: str
    workout_type: str
    prescription: PlanningWorkoutPrescription = Field(
        default_factory=PlanningWorkoutPrescription
    )
    target_load: float | None = None
    target_duration_s: float | None = None
    adopted_at: str
    readiness_band: str | None = None
    activity_id: int | None = None
    match_confirmed: bool = False
    match_confidence: float | None = None
    actual_load: float | None = None
    actual_duration_s: float | None = None
    # Uncapped on purpose: 1.4 means the session was overshot, and clamping it
    # would be indistinguishable from having done exactly what was prescribed.
    completion: float | None = None
    basis: Literal["load", "duration"] | None = None
    load_ratio: float | None = None
    duration_ratio: float | None = None
    state: Literal["current", "missing"]
    reason: str | None = None


class RoutineHistoryResponse(BaseModel):
    # Absent when the listing is unbounded, which is the default.
    before: _Date | None = None
    limit: int
    items: list[RoutineSessionResponse]
    matched: int
    median_completion: float | None = None


class RoutineDeleteResponse(BaseModel):
    routine_workout_id: int
    deleted: bool
