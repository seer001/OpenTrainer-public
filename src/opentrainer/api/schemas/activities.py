"""Pydantic contracts for activity browsing and calendar responses."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from opentrainer.api.schemas.planning import PlanningWorkoutPrescription
from opentrainer.api.schemas.settings import (
    SyncCoverageResponse,
    SyncErrorResponse,
    SyncRunResponse,
)


class TagRef(BaseModel):
    id: int
    name: str
    color: str | None = None


class EquipmentRef(BaseModel):
    id: int
    category_id: int
    category: str
    name: str
    brand: str | None = None


class ActivityTypeRef(BaseModel):
    id: int
    name: str
    sport: str | None = None
    color: str | None = None


class ActivityAnnotation(BaseModel):
    title: str | None = None
    notes: str | None = None
    activity_type_id: int | None = None
    route_name: str | None = None
    include_in_vo2max: bool = True
    version: int = 1
    updated_at: str | None = None


class ActivityAnalysis(BaseModel):
    trimp: float | None = None
    trimp_method: str | None = None
    effective_vo2max: float | None = None
    vo2max_method: str | None = None
    aerobic_decoupling: float | None = None
    algorithm_version: str
    computed_at: str


class ActivityMetrics(BaseModel):
    """Everything the device recorded that the list columns do not carry.

    The activities table has 65 columns and this contract exposed 29 fields.
    The rest were parsed, stored, and never left the backend — so an activity
    page could not show its own cadence while the performance page showed a
    ten-activity rolling average of it.

    Every field is optional: coverage varies by sport and by device, and a
    missing value is reported as missing rather than as zero.
    """

    model_config = ConfigDict(extra="forbid")

    # Effort as the device scored it.
    min_hr: int | None = None
    training_effect_aerobic: float | None = None
    training_effect_anaerobic: float | None = None
    training_load_focus: str | None = None
    aerobic_te_label: str | None = None
    anaerobic_te_label: str | None = None
    body_battery_delta: float | None = None
    # Only ever present in the stream, never in the summary.
    performance_condition: float | None = None
    performance_condition_min: float | None = None
    performance_condition_max: float | None = None
    moderate_intensity_min: int | None = None
    vigorous_intensity_min: int | None = None

    # Running form, per activity rather than as a rolling mean.
    avg_cadence_spm: float | None = None
    max_cadence_spm: float | None = None
    avg_stride_length_m: float | None = None
    avg_vertical_oscillation_cm: float | None = None
    avg_vertical_ratio_pct: float | None = None
    avg_ground_contact_time_ms: float | None = None
    avg_gct_balance_pct: float | None = None
    avg_running_power_w: float | None = None
    np_running_power_w: float | None = None
    grade_adjusted_pace_s_per_km: float | None = None

    # Power.
    avg_power_w: float | None = None
    np_power_w: float | None = None
    max_power_w: float | None = None
    min_power_w: float | None = None
    intensity_factor: float | None = None
    ftp_at_activity: float | None = None
    total_work_kj: float | None = None

    # Terrain, time and conditions.
    total_descent_m: float | None = None
    moving_duration_s: float | None = None
    total_steps: int | None = None
    sweat_loss_ml: float | None = None
    weather_temp_c: float | None = None
    weather_temp_max_c: float | None = None
    weather_temp_min_c: float | None = None

    # Stamina, as a percentage of full.
    stamina_potential_begin_pct: float | None = None
    stamina_potential_end_pct: float | None = None
    stamina_min_available_pct: float | None = None

    # What the athlete told Garmin, on this schema's scales. Distinct from the
    # top-level `rpe`/`feeling`, which are what they told this application.
    garmin_rpe: int | None = Field(default=None, ge=1, le=10)
    garmin_feel: int | None = Field(default=None, ge=1, le=5)


class ActivityListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    source: str
    source_activity_id: str | None = None
    date: str
    start_time: str
    end_time: str | None = None
    sport: str
    sub_sport: str | None = None
    title: str | None = None
    notes: str | None = None
    route_name: str | None = None
    distance_m: float | None = None
    duration_s: float | None = None
    pace_s_per_km: float | None = None
    calories: float | None = None
    elevation_gain_m: float | None = None
    avg_hr: int | None = None
    max_hr: int | None = None
    load: float | None = None
    exercise_load: float | None = None
    tss: float | None = None
    rpe: int | None = Field(default=None, ge=1, le=10)
    feeling: int | None = Field(default=None, ge=1, le=5)
    excluded: bool
    annotation: ActivityAnnotation | None = None
    activity_type: ActivityTypeRef | None = None
    tags: list[TagRef]
    equipment: list[EquipmentRef]
    analysis: ActivityAnalysis | None = None
    metrics: ActivityMetrics | None = None


class ActivityListResponse(BaseModel):
    items: list[ActivityListItem]
    page: int
    page_size: int
    total: int


class ActivityAnnotationPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=0)
    title: str | None = None
    notes: str | None = None
    activity_type_id: int | None = None
    route_name: str | None = None
    include_in_vo2max: bool | None = None
    rpe: int | None = Field(default=None, ge=1, le=10)
    feeling: int | None = Field(default=None, ge=1, le=5)


class ActivityAnnotationResource(BaseModel):
    activity_id: int
    title: str | None = None
    notes: str | None = None
    activity_type_id: int | None = None
    route_name: str | None = None
    include_in_vo2max: bool
    rpe: int | None = Field(default=None, ge=1, le=10)
    feeling: int | None = Field(default=None, ge=1, le=5)
    version: int
    created_at: str
    updated_at: str


class TagReplacement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tag_ids: list[int]


class EquipmentReplacement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    equipment_ids: list[int]


class LapProvenance(BaseModel):
    source_lap_key: str | None = None
    archive_capture_id: int | None = None


class AutoSplitItem(BaseModel):
    split_index: int
    distance_m: float
    duration_s: float
    avg_hr: int | None = None
    avg_pace_s_per_km: float
    elevation_gain_m: float | None = None


class AutoSplitsResponse(BaseModel):
    """Even splits computed from the record stream.

    Garmin's laps are wherever the athlete pressed the button, so they answer
    a different question from "how did the pace hold up over the distance".
    """

    activity_id: int
    split_distance_m: float
    items: list[AutoSplitItem]
    source: str


class LapItem(BaseModel):
    lap_index: int
    duration_s: float | None = None
    distance_m: float | None = None
    avg_hr: int | None = None
    avg_pace_s_per_km: float | None = None
    avg_power_w: float | None = None
    source: str
    lap_kind: Literal["lap", "event", "unknown"]
    quality_flag: Literal[
        "ok",
        "zero_distance",
        "short_event",
        "missing_distance",
        "legacy_unclassified",
    ]
    is_canonical: bool
    provenance: LapProvenance


class LapCoverage(BaseModel):
    state: Literal[
        "unknown",
        "pending",
        "present",
        "complete",
        "partial",
        "failed",
        "not_provided",
    ]
    source: str | None = None
    parser_version: str | None = None
    item_count: int = Field(ge=0)
    checked_at: str | None = None
    last_success_at: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class LapsResponse(BaseModel):
    activity_id: int
    raw: bool
    canonical_count: int = Field(ge=0)
    hidden_count: int = Field(ge=0)
    coverage: LapCoverage
    items: list[LapItem]


class ZoneItem(BaseModel):
    zone_type: str
    zone_index: int
    time_s: float | None = None
    low_bound: float | None = None
    high_bound: float | None = None


class ZonesResponse(BaseModel):
    activity_id: int
    items: list[ZoneItem]


MovementState = Literal["running", "walking", "stopped", "unknown"]
IntensityState = Literal["available", "missing", "unsupported", "stale_basis"]


class IntensityBasis(BaseModel):
    kind: str
    sport: str | None = None
    value: float | None = None
    unit: str | None = None
    cutpoints: list[float] = Field(default_factory=list, max_length=4)
    source_date: str
    method: str
    quality: str | None = None
    max_age_days: int | None = Field(default=None, ge=0)
    age_days: int | None = Field(default=None, ge=0)
    source_id: int | None = None
    normalized_legacy_input: bool = False


class IntensityZone(BaseModel):
    key: str
    label: str
    semantic_token: str
    lower_bound: float | None = None
    upper_bound: float | None = None
    lower_inclusive: bool
    upper_inclusive: bool


class TimeInZone(BaseModel):
    zone_key: str
    duration_s: float = Field(ge=0)
    ratio: float | None = Field(default=None, ge=0, le=1)


class IntensityMetric(BaseModel):
    key: Literal["hr", "pace", "running_power", "cycling_power", "cadence"]
    state: IntensityState
    unit: Literal["bpm", "s_per_km", "w", "spm", "rpm"]
    direction: Literal["higher", "lower"]
    basis: IntensityBasis | None = None
    zones: list[IntensityZone]
    time_in_zone: list[TimeInZone]
    data_coverage: float | None = Field(default=None, ge=0, le=1)
    observed_duration_s: float = Field(ge=0)
    unclassified_duration_s: float = Field(ge=0)
    missing_reason: str | None = None


class IntensityTimeline(BaseModel):
    source_point_count: int = Field(ge=0)
    returned_point_count: int = Field(ge=0)
    downsampled: bool
    elapsed_span_s: float = Field(ge=0)
    eligible_duration_s: float = Field(ge=0)
    summary_duration_s: float | None = Field(default=None, ge=0)
    coverage: float | None = Field(default=None, ge=0, le=1)
    gap_s: float = Field(ge=0)
    invalid_interval_count: int = Field(ge=0)
    max_gap_s: float = Field(gt=0)


class RunWalkAnalysis(BaseModel):
    state: Literal["available", "unsupported"]
    classifier_version: str
    running_s: float = Field(ge=0)
    walking_s: float = Field(ge=0)
    stopped_s: float = Field(ge=0)
    unknown_s: float = Field(ge=0)
    gap_s: float = Field(ge=0)
    denominator_s: float = Field(ge=0)
    running_ratio: float | None = Field(default=None, ge=0, le=1)
    walking_ratio: float | None = Field(default=None, ge=0, le=1)
    transition_count: int = Field(ge=0)
    classified_coverage: float | None = Field(default=None, ge=0, le=1)
    quality: Literal["current", "partial", "missing", "unsupported"]
    reason: str | None = None


class IntensityPoint(BaseModel):
    timestamp: str
    elapsed_s: float
    hr_zone: str | None = None
    pace_zone: str | None = None
    power_zone: str | None = None
    cadence_band: str | None = None
    movement_state: MovementState
    segment_break_before: bool


class IntensityProvenance(BaseModel):
    source_owner: str
    formula_owner: str
    as_of: str


class ActivityIntensityResponse(BaseModel):
    activity_id: int
    sport: str
    algorithm_version: str
    timeline: IntensityTimeline
    metrics: list[IntensityMetric]
    run_walk: RunWalkAnalysis
    points: list[IntensityPoint]
    warnings: list[str]
    provenance: IntensityProvenance


class RoutePoint(BaseModel):
    timestamp: str
    elapsed_s: float
    lat: float
    lon: float
    pace_s_per_km: float | None = None
    pace_zone: str | None = None
    movement_state: MovementState | None = None
    segment_break_before: bool | None = None


class RouteResponse(BaseModel):
    activity_id: int
    source_point_count: int
    downsampled: bool
    points: list[RoutePoint]


class StreamPoint(BaseModel):
    timestamp: str
    elapsed_s: float
    value: float
    hr_zone: str | None = None
    pace_zone: str | None = None
    power_zone: str | None = None
    cadence_band: str | None = None
    movement_state: MovementState | None = None
    segment_break_before: bool | None = None


class StreamsResponse(BaseModel):
    activity_id: int
    source_point_count: int
    returned_point_count: int
    downsampled: bool
    available_series: list[str]
    series: dict[str, list[StreamPoint]]


class TagReplacementResponse(BaseModel):
    activity_id: int
    tags: list[TagRef]


class EquipmentReplacementResponse(BaseModel):
    activity_id: int
    equipment: list[EquipmentRef]


class DailyAnalysisPoint(BaseModel):
    """One persisted daily-analysis snapshot with calculation provenance."""

    date: str
    ctl: float | None = None
    atl: float | None = None
    tsb: float | None = None
    ctl_pct_all_time_max: float | None = None
    atl_pct_all_time_max: float | None = None
    ac_ratio: float | None = None
    monotony: float | None = None
    training_strain: float | None = None
    effective_vo2max_shape: float | None = None
    marathon_shape: float | None = None
    recovery_score: float | None = None
    recovery_band: Literal["green", "yellow", "red", "unknown"] | None = None
    algorithm_version: str
    computed_at: str


class DailyAnalysisLatest(DailyAnalysisPoint):
    """The newest snapshot, plus what a reader needs to interpret it.

    A bare `CTL 49` is not readable on its own. These fields say where the
    value sits against this athlete's own history and which band it falls in,
    so the interface does not have to keep its own copy of the thresholds. They
    live only on the latest point because that is the one shown as a figure —
    the series is read as a shape.
    """

    ctl_max: float | None = None
    atl_max: float | None = None
    tsb_band: Literal["high_fatigue", "productive", "neutral", "fresh"] | None = None
    ac_ratio_band: (
        Literal["low_load", "balanced", "elevated_load", "high_load", "unknown"] | None
    ) = None


class PerformanceShapeData(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    as_of: str
    days: int = Field(ge=1)
    source: str
    algorithm_version: str
    latest: DailyAnalysisLatest
    points: list[DailyAnalysisPoint]


class PredictionBasis(BaseModel):
    distance_key: str
    activity_id: int
    date: str
    duration_s: float


class PredictionQuality(BaseModel):
    level: Literal["good", "stale", "extrapolated"]
    basis_age_days: int
    distance_ratio: float
    reason: str | None = None


class ShapeAdjustment(BaseModel):
    applied: bool
    source: str
    effective_vo2max_shape: float | None = None
    marathon_shape: float | None = None
    value_pct: float | None = None
    reason: str


class PrognosisQuality(BaseModel):
    level: Literal["good", "insufficient"]
    sample_count: int = Field(ge=0)
    reason: str | None = None


class PrognosisItem(BaseModel):
    target_key: str
    label: str
    model: str
    predicted_s: float
    # The athlete's own result at this distance, when they have one.
    best_s: float | None = None
    best_on: str | None = None
    basis: PredictionBasis
    shape_adjustment_pct: float | None = None
    quality: PredictionQuality


class PrognosisData(BaseModel):
    as_of: str | None = None
    items: list[PrognosisItem]
    shape_adjustment: ShapeAdjustment
    quality: PrognosisQuality


class PerformanceCurveQuality(BaseModel):
    level: Literal["sufficient", "insufficient"]
    sample_count: int = Field(ge=0)
    stream_activity_count: int | None = Field(
        default=None,
        ge=0,
        exclude_if=lambda value: value is None,
    )
    gap_count: int | None = Field(
        default=None,
        ge=0,
        exclude_if=lambda value: value is None,
    )
    gap_activity_count: int | None = Field(
        default=None,
        ge=0,
        exclude_if=lambda value: value is None,
    )
    reason: str | None = None


class DailyNoteResponse(BaseModel):
    date: str
    mental_state: int | None = None
    fatigue: int | None = None
    stress: int | None = None
    soreness: int | None = None
    note: str | None = None
    updated_at: str


class RaceResource(BaseModel):
    id: int
    date: str
    distance_m: float
    duration_s: float
    name: str | None = None
    placement: int | None = None
    field_size: int | None = None
    activity_id: int | None = None
    note: str | None = None


class RaceListResponse(BaseModel):
    items: list[RaceResource]


class RacePayload(BaseModel):
    """A race the athlete ran, usually derived from an activity.

    Distance and duration are required: a race with neither can calibrate
    nothing, which is the reason to record one at all.
    """

    model_config = ConfigDict(extra="forbid")

    date: str
    distance_m: float = Field(gt=0)
    duration_s: float = Field(gt=0)
    name: str | None = None
    placement: int | None = Field(default=None, ge=1)
    field_size: int | None = Field(default=None, ge=1)
    activity_id: int | None = None
    note: str | None = None


class RaceDeleteResponse(BaseModel):
    id: int
    deleted: bool


class HealthEventResource(BaseModel):
    id: int
    event_type: Literal["injury", "illness"]
    start_date: str
    end_date: str | None = None
    severity: int | None = None
    body_part: str | None = None
    title: str
    notes: str | None = None
    created_at: str
    updated_at: str


class RecoveryStatusResponse(BaseModel):
    score: float | None = None
    light: Literal["green", "yellow", "red", "unknown"]
    components: dict[str, float]
    source_dates: dict[str, date]
    freshness: dict[str, Literal["current", "stale", "missing"]]
    missing_reasons: list[str]
    subjective: dict[str, float]
    active_health_events: list[HealthEventResource]
    algorithm_version: str


class RecoveryData(BaseModel):
    date: str
    status: RecoveryStatusResponse
    note: DailyNoteResponse | None = None
    health_events: list[HealthEventResource]


class ActivityDashboardPanelData(BaseModel):
    count: int = 0
    distance_m: float = 0.0
    duration_s: float = 0.0
    load: float = 0.0


class LoadDashboardPanelData(DailyAnalysisLatest):
    """The dashboard load panel shows the same figures the performance page does.

    It previously declared its own four floats, which meant the interpretation
    fields — peak, percentage, band — were computed, sent, and then dropped on
    the way out. Inheriting keeps one definition of what a load snapshot is.
    """


class PerformanceDashboardPanelData(PerformanceShapeData):
    pass


class RecoveryDashboardPanelData(RecoveryData):
    pass


class PrognosisDashboardPanelData(PrognosisData):
    pass


class TrainingPlanDashboardPanelData(BaseModel):
    planned_count: int = 0
    target_load: float = 0.0
    target_duration_s: float = 0.0


class SyncDashboardPanelData(BaseModel):
    last: SyncRunResponse | None = None
    n_activities: int = 0
    latest_activity: str | None = None
    coverage: SyncCoverageResponse
    partial_errors: list[SyncErrorResponse] = Field(default_factory=list)


class DashboardPanelBase(BaseModel):
    title: str
    configurable: bool
    status: Literal["ok", "maintenance"]
    reason: str | None = None


class ActivityDashboardPanel(DashboardPanelBase):
    id: Literal["activity_browser"]
    data: ActivityDashboardPanelData | None


class LoadDashboardPanel(DashboardPanelBase):
    id: Literal["load"]
    data: LoadDashboardPanelData | None


class PerformanceDashboardPanel(DashboardPanelBase):
    id: Literal["performance"]
    data: PerformanceDashboardPanelData | None


class RecoveryDashboardPanel(DashboardPanelBase):
    id: Literal["recovery"]
    data: RecoveryDashboardPanelData | None


class PrognosisDashboardPanel(DashboardPanelBase):
    id: Literal["prognosis"]
    data: PrognosisDashboardPanelData | None


class TrainingPlanDashboardPanel(DashboardPanelBase):
    id: Literal["training_plan"]
    data: TrainingPlanDashboardPanelData | None


class SyncDashboardPanel(DashboardPanelBase):
    id: Literal["sync"]
    data: SyncDashboardPanelData | None


DashboardPanelId = Literal[
    "activity_browser",
    "load",
    "performance",
    "recovery",
    "prognosis",
    "training_plan",
    "sync",
]


DashboardPanel = Annotated[
    ActivityDashboardPanel
    | LoadDashboardPanel
    | PerformanceDashboardPanel
    | RecoveryDashboardPanel
    | PrognosisDashboardPanel
    | TrainingPlanDashboardPanel
    | SyncDashboardPanel,
    Field(discriminator="id"),
]


class AnalysisFreshnessResponse(BaseModel):
    status: str
    reasons: list[str]
    latest_snapshot_date: str | None = None
    requested_date: str
    schema_version: int
    required_schema_version: int
    migration_required: bool
    source_revision: int | None = None
    built_revision: int | None = None
    last_built_as_of: str | None = None


class DashboardResponse(BaseModel):
    from_: str = Field(alias="from")
    to: str
    analysis: AnalysisFreshnessResponse
    panels: list[DashboardPanel]


class DashboardPanelResponse(BaseModel):
    from_: str = Field(alias="from")
    to: str
    analysis: AnalysisFreshnessResponse
    panel: DashboardPanel


class PerformanceShapeResponse(PerformanceShapeData):
    pass


class PrognosisResponse(PrognosisData):
    pass


class CurvePoint(BaseModel):
    date: str
    activity_id: int
    distance_m: float | None = None
    duration_s: int
    best_value: float
    coverage: float = Field(ge=0.0, le=1.0)
    value: float


class PerformanceCurveResponse(BaseModel):
    metric: str
    unit: str
    days: int
    from_: str | None = Field(default=None, alias="from")
    to: str | None = None
    as_of: str | None = None
    better_direction: Literal["lower", "higher"]
    semantics: str
    points: list[CurvePoint]
    quality: PerformanceCurveQuality


class RecoveryResponse(RecoveryData):
    pass


class IntradayPoint(BaseModel):
    timestamp: str
    value: float


class IntradaySeries(BaseModel):
    unit: str
    points: list[IntradayPoint]


class IntradayResponse(BaseModel):
    """One local day of continuous samples, keyed by series name.

    Heart rate, stress and blood oxygen are recorded all day, every day, and
    had no endpoint at all, so the application could not reach them. The
    daily wellness summary is derived from them; this is the samples.
    """

    date: str
    series: dict[str, IntradaySeries]


class RecoveryHistoryPoint(BaseModel):
    date: date
    score: float | None = None
    light: Literal["green", "yellow", "red", "unknown"] = "unknown"
    resting_hr_bpm: float | None = None
    hrv_last_night_ms: float | None = None
    hrv_weekly_avg_ms: float | None = None
    sleep_duration_h: float | None = None
    sleep_debt_h: float | None = None
    weight_kg: float | None = None
    body_fat_pct: float | None = None
    algorithm_version: str | None = None


class RecoveryHistoryResponse(BaseModel):
    from_: str = Field(alias="from")
    to: str
    points: list[RecoveryHistoryPoint]
    source: str


class DailyNotePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mental_state: int | None = Field(default=None, ge=1, le=5)
    fatigue: int | None = Field(default=None, ge=1, le=5)
    stress: int | None = Field(default=None, ge=1, le=5)
    soreness: int | None = Field(default=None, ge=1, le=5)
    note: str | None = None


class ManualActivityPayload(BaseModel):
    """An activity entered by hand.

    Only the start time and sport are required — someone recording a gym
    session may know nothing else, and a field left out stays missing rather
    than being stored as zero.
    """

    model_config = ConfigDict(extra="forbid")

    start_time: datetime
    sport: str = Field(min_length=1, max_length=64)
    sub_sport: str | None = Field(default=None, max_length=64)
    end_time: datetime | None = None
    duration_s: float | None = Field(default=None, gt=0, le=86_400 * 7)
    distance_m: float | None = Field(default=None, ge=0, le=1_000_000)
    calories: float | None = Field(default=None, ge=0, le=50_000)
    elevation_gain_m: float | None = Field(default=None, ge=0, le=30_000)
    avg_hr: int | None = Field(default=None, gt=0, le=250)
    max_hr: int | None = Field(default=None, gt=0, le=250)
    rpe: int | None = Field(default=None, ge=1, le=10)
    feeling: int | None = Field(default=None, ge=1, le=5)


class ManualActivityResponse(BaseModel):
    activity_id: int
    # Set when an existing activity looks like the same session. Reported so a
    # person can decide, never acted on automatically.
    possible_duplicate_of: int | None = None


class BodyMeasurementPayload(BaseModel):
    """One day's body composition, as a scale or an InBody report gives it.

    Only `weight_kg` is required: a bathroom scale supplies one number, and a
    body-composition scan supplies the rest. Omitted fields stay missing rather
    than being written as zero.
    """

    model_config = ConfigDict(extra="forbid")

    weight_kg: float = Field(gt=0, le=500)
    body_fat_pct: float | None = Field(default=None, ge=0, le=100)
    muscle_mass_kg: float | None = Field(default=None, gt=0, le=500)
    body_water_pct: float | None = Field(default=None, ge=0, le=100)
    bmi: float | None = Field(default=None, gt=0, le=200)
    note: str | None = Field(default=None, max_length=2000)


class BodyMeasurement(BaseModel):
    date: str
    weight_kg: float
    body_fat_pct: float | None = None
    muscle_mass_kg: float | None = None
    body_water_pct: float | None = None
    bmi: float | None = None
    source: str
    note: str | None = None


class BodyMeasurementListResponse(BaseModel):
    from_date: str = Field(alias="from")
    to_date: str = Field(alias="to")
    items: list[BodyMeasurement]

    model_config = ConfigDict(populate_by_name=True)


class HealthEventPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_type: Literal["injury", "illness"]
    start_date: date
    end_date: date | None = None
    severity: int | None = Field(default=None, ge=1, le=5)
    body_part: str | None = None
    title: str
    notes: str | None = None


class HealthEventPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_type: Literal["injury", "illness"] | None = None
    start_date: date | None = None
    end_date: date | None = None
    severity: int | None = Field(default=None, ge=1, le=5)
    body_part: str | None = None
    title: str | None = None
    notes: str | None = None


class CalendarActivity(BaseModel):
    id: int
    sport: str
    title: str | None = None
    distance_m: float | None = None
    duration_s: float | None = None
    load: float | None = None
    # Enough to read a training log without opening each day: what kind of
    # session it was, how hard, and at what pace.
    avg_hr: int | None = None
    activity_type: str | None = None
    pace_s_per_km: float | None = None


class PlannedWorkout(BaseModel):
    id: int
    plan_id: int
    date: str
    sport: str
    workout_type: str
    prescription: PlanningWorkoutPrescription | None = None
    target_load: float | None = None
    target_duration_s: float | None = None
    status: str
    notes: str | None = None


class CalendarSummary(BaseModel):
    activity_count: int
    distance_m: float
    duration_s: float
    load: float


class CalendarDayNote(BaseModel):
    """How a day felt, in the athlete's own words and numbers."""

    note: str | None = None
    mental_state: int | None = None
    fatigue: int | None = None
    stress: int | None = None
    soreness: int | None = None


class CalendarDay(BaseModel):
    date: str
    summary: CalendarSummary
    activities: list[CalendarActivity]
    planned_workouts: list[PlannedWorkout]
    # The write endpoint for these has existed all along and nothing linked to
    # it, so the table stayed empty. Carrying the note here puts it where the
    # day is actually read.
    note: CalendarDayNote | None = None


class ActivityCalendarResponse(BaseModel):
    from_: str = Field(alias="from")
    to: str
    days: list[CalendarDay]
