"""Typed contracts for Analysis Core parity endpoints.

These models deliberately describe reader-facing values instead of exposing
arbitrary pandas records.  Every top-level response carries the calculation
version and an explicit data-coverage state.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AnalyticsModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnalyticsCoverage(AnalyticsModel):
    state: Literal["current", "partial", "missing"]
    ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    sample_count: int = Field(default=0, ge=0)
    expected_count: int | None = Field(default=None, ge=0)
    reason: str | None = None


class AnalyticsMetricCoverage(AnalyticsCoverage):
    metric: str
    unit: str


class AnalyticsProvenance(AnalyticsModel):
    source_owner: str
    formula_owner: str
    method: str
    sources: list[str]
    source_date: date | None = None
    quality: str | None = None


class PerformanceLoadPoint(AnalyticsModel):
    date: date
    trimp: float = Field(ge=0.0)
    ctl: float = Field(ge=0.0)
    atl: float = Field(ge=0.0)
    tsb: float
    ac_ratio: float | None = Field(default=None, ge=0.0)
    monotony: float | None = Field(default=None, ge=0.0)
    strain: float | None = Field(default=None, ge=0.0)


class SportLoadPoint(AnalyticsModel):
    date: date
    group: str
    ctl: float = Field(ge=0.0)


class RelativeTrimpPoint(AnalyticsModel):
    activity_id: int
    trimp: float = Field(ge=0.0)
    hours: float = Field(ge=0.0)
    relative_trimp: float = Field(ge=0.0)


class PerformanceLoadLatest(AnalyticsModel):
    ctl: float = Field(ge=0.0)
    atl: float = Field(ge=0.0)
    tsb: float
    ac_ratio: float | None = Field(default=None, ge=0.0)
    workload_band: str
    easy_trimp: float | None = None


class PerformanceLoadResponse(AnalyticsModel):
    from_date: date = Field(alias="from")
    to: date
    as_of: date
    days: int = Field(ge=1, le=730)
    algorithm_version: str
    coverage: AnalyticsCoverage
    missing_reason: str | None = None
    latest: PerformanceLoadLatest | None = None
    points: list[PerformanceLoadPoint]
    sport_ctl: list[SportLoadPoint]
    relative_trimp: list[RelativeTrimpPoint]


class EffectiveVo2Point(AnalyticsModel):
    activity_id: int
    date: date
    vo2max: float = Field(gt=0.0)


class NativeVo2Point(AnalyticsModel):
    date: date
    running: float | None = Field(default=None, gt=0.0)
    cycling: float | None = Field(default=None, gt=0.0)


class EffectiveVo2Shape(AnalyticsModel):
    estimate: float | None = Field(default=None, gt=0.0)
    shape: float | None = Field(default=None, gt=0.0)
    sample_count: int = Field(ge=0)
    range_start: date | None = None
    range_end: date | None = None
    correction_factor: float = Field(gt=0.0)
    freshness: str
    freshness_days: int | None = Field(default=None, ge=0)
    reason: str | None = None
    algorithm_version: str


class MarathonShapeResponse(AnalyticsModel):
    shape_pct: float = Field(ge=0.0)
    mileage_component: float = Field(ge=0.0)
    long_run_component: float = Field(ge=0.0)
    weekly_mileage_km: float = Field(ge=0.0)
    long_run_completion: float = Field(ge=0.0, le=1.0)
    target_distance_km: float = Field(gt=0.0)
    mileage_weight: float = Field(ge=0.0, le=1.0)
    mileage_window_weeks: int = Field(ge=1)
    long_run_window_weeks: int = Field(ge=1)
    long_run_count: int = Field(ge=0)
    freshness: str
    freshness_days: int | None = Field(default=None, ge=0)
    reason: str | None = None
    algorithm_version: str


class DanielsPace(AnalyticsModel):
    zone: str
    seconds_per_km: float = Field(gt=0.0)


class PbProgressionPoint(AnalyticsModel):
    distance_key: str
    date: date
    duration_s: float = Field(gt=0.0)
    is_new_pb: bool


class PerformanceFitnessResponse(AnalyticsModel):
    from_date: date = Field(alias="from")
    to: date
    as_of: date
    days: int = Field(ge=1, le=730)
    algorithm_version: str
    coverage: AnalyticsCoverage
    missing_reason: str | None = None
    effective_vo2: EffectiveVo2Shape
    effective_vo2_points: list[EffectiveVo2Point]
    native_vo2_points: list[NativeVo2Point]
    marathon_shape: MarathonShapeResponse
    vdot: float | None = Field(default=None, gt=0.0)
    # Which basis the paces came from: a race best inside the window, or the
    # effective VO2max when there was none. They are not equally trustworthy.
    vdot_basis: Literal["race_bests", "effective_vo2max"] | None = None
    daniels_paces: list[DanielsPace]
    pb_progression: list[PbProgressionPoint]


RunningFormMetric = Literal[
    "cadence",
    "stride_length",
    "vertical_oscillation",
    "vertical_ratio",
    "ground_contact_time",
    "ground_contact_balance",
    "running_power",
    "grade_adjusted_pace",
]


class RunningFormPoint(AnalyticsModel):
    activity_id: int
    date: date
    sport: str
    metric: RunningFormMetric
    value: float = Field(gt=0.0)
    rolling_10: float = Field(gt=0.0)
    unit: str


class RunningFormResponse(AnalyticsModel):
    from_date: date = Field(alias="from")
    to: date
    as_of: date
    days: int = Field(ge=1, le=730)
    algorithm_version: str
    coverage: AnalyticsCoverage
    metric_coverage: list[AnalyticsMetricCoverage]
    missing_reason: str | None = None
    provenance: AnalyticsProvenance
    points: list[RunningFormPoint]


ThresholdMethod = Literal["garmin", "dfa_a1", "hr_deflection", "friel_tt"]


class ThresholdPoint(AnalyticsModel):
    date: date
    activity_id: int | None = None
    method: ThresholdMethod
    sport: str | None = None
    lthr_bpm: float | None = Field(default=None, gt=0.0)
    lt_pace_s_per_km: float | None = Field(default=None, gt=0.0)
    lt_power_w: float | None = Field(default=None, gt=0.0)
    hrvt1_bpm: float | None = Field(default=None, gt=0.0)
    hrvt1_pace_s_per_km: float | None = Field(default=None, gt=0.0)
    hrvt2_bpm: float | None = Field(default=None, gt=0.0)
    hrvt2_pace_s_per_km: float | None = Field(default=None, gt=0.0)
    alpha1_mean: float | None = Field(default=None, ge=0.0)
    artifact_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    quality: str | None = None


class ThresholdLatest(AnalyticsModel):
    running_lthr_bpm: float | None = Field(default=None, gt=0.0)
    running_lt_pace_s_per_km: float | None = Field(default=None, gt=0.0)
    running_lt_power_w: float | None = Field(default=None, gt=0.0)
    cycling_lthr_bpm: float | None = Field(default=None, gt=0.0)
    dfa_hrvt1_bpm: float | None = Field(default=None, gt=0.0)
    dfa_hrvt2_bpm: float | None = Field(default=None, gt=0.0)


class ThresholdsResponse(AnalyticsModel):
    from_date: date = Field(alias="from")
    to: date
    as_of: date
    days: int = Field(ge=1, le=730)
    algorithm_version: str
    coverage: AnalyticsCoverage
    metric_coverage: list[AnalyticsMetricCoverage]
    missing_reason: str | None = None
    provenance: list[AnalyticsProvenance]
    latest: ThresholdLatest
    points: list[ThresholdPoint]


class CyclingFtpPoint(AnalyticsModel):
    date: date
    activity_id: int | None = None
    method: Literal["hr_deflection", "friel_tt"]
    ftp_w: float = Field(gt=0.0)
    quality: str | None = None


class CyclingFtpProvenance(AnalyticsModel):
    method: Literal["hr_deflection", "friel_tt_rolling_max", "none"]
    source_date: date | None = None
    activity_id: int | None = None
    quality: str | None = None
    rolling_window_days: int | None = Field(default=None, ge=1)


class CyclingWeeklyLoad(AnalyticsModel):
    week_end: date
    tss: float = Field(ge=0.0)
    if_mean: float | None = Field(default=None, ge=0.0)
    rides: int = Field(ge=0)
    tss_coverage: float = Field(ge=0.0, le=1.0)


class CyclingZonePoint(AnalyticsModel):
    week_end: date
    zone_index: int = Field(ge=1)
    hours: float = Field(ge=0.0)


class CyclingVolumePoint(AnalyticsModel):
    week_end: date
    distance_km: float = Field(ge=0.0)
    moving_time_h: float = Field(ge=0.0)
    ride_count: int = Field(ge=0)
    moving_average_distance_km: float = Field(ge=0.0)
    moving_average_time_h: float = Field(ge=0.0)


class CyclingResponse(AnalyticsModel):
    from_date: date = Field(alias="from")
    to: date
    as_of: date
    days: int = Field(ge=1, le=730)
    algorithm_version: str
    coverage: AnalyticsCoverage
    component_coverage: list[AnalyticsMetricCoverage]
    missing_reason: str | None = None
    provenance: list[AnalyticsProvenance]
    rides_total: int = Field(ge=0)
    moving_time_h: float = Field(ge=0.0)
    distance_km: float = Field(ge=0.0)
    cycling_vo2max: float | None = Field(default=None, gt=0.0)
    latest_ftp_w: float | None = Field(default=None, gt=0.0)
    ftp_provenance: CyclingFtpProvenance
    ftp_points: list[CyclingFtpPoint]
    weekly_load: list[CyclingWeeklyLoad]
    zones: list[CyclingZonePoint]
    volume: list[CyclingVolumePoint]


class WeeklyReportRow(AnalyticsModel):
    week_end: date
    distance_km: float = Field(ge=0.0)
    moving_time_h: float = Field(ge=0.0)
    activity_count: int = Field(ge=0)
    trimp: float = Field(ge=0.0)
    ramp_pct: float | None = None
    ramp_flag: bool
    zone_hours: dict[str, float] = Field(default_factory=dict)
    easy_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    hard_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    zone_coverage: float | None = Field(default=None, ge=0.0, le=1.0)


class WeeklyReportResponse(AnalyticsModel):
    from_date: date = Field(alias="from")
    to: date
    weeks: int = Field(ge=1, le=52)
    algorithm_version: str
    coverage: AnalyticsCoverage
    missing_reason: str | None = None
    latest_tsb: float | None = None
    vo2max_direction: Literal["up", "flat", "down"] | None = None
    items: list[WeeklyReportRow]


class MileagePoint(AnalyticsModel):
    period_end: date
    distance_km: float = Field(ge=0.0)
    moving_time_h: float = Field(ge=0.0)
    count: int = Field(ge=0)
    moving_average_distance_km: float = Field(ge=0.0)
    moving_average_time_h: float = Field(ge=0.0)


class PersonalBest(AnalyticsModel):
    distance_key: str
    label: str
    meters: float = Field(gt=0.0)
    duration_s: float = Field(gt=0.0)
    achieved_on: date
    activity_id: int


class DistributionRow(AnalyticsModel):
    key: str
    count: int = Field(ge=0)
    distance_km: float = Field(ge=0.0)
    moving_time_h: float = Field(ge=0.0)
    share_pct: float = Field(ge=0.0, le=100.0)


class ClimbSummary(AnalyticsModel):
    group: Literal["hike", "trail"]
    activity_count: int = Field(ge=0)
    elevation_gain_m: float = Field(ge=0.0)
    moving_time_h: float = Field(ge=0.0)
    median_ascent_rate_m_per_h: float | None = Field(default=None, ge=0.0)


class StreakSummary(AnalyticsModel):
    current: int = Field(ge=0)
    longest: int = Field(ge=0)
    longest_start: date | None = None
    longest_end: date | None = None


class CalendarPoint(AnalyticsModel):
    date: date
    value: float = Field(ge=0.0)
    iso_week: int = Field(ge=1, le=53)
    weekday: int = Field(ge=0, le=6)


class SeasonPoint(AnalyticsModel):
    year: int
    day_of_year: int = Field(ge=1, le=366)
    cumulative: float = Field(ge=0.0)


class AchievementRecord(AnalyticsModel):
    kind: Literal["personal_record", "badge"]
    key: str
    name: str
    achieved_at: str | None = None
    value: float | None = None
    unit: str | None = None


class StatisticsResponse(AnalyticsModel):
    from_date: date = Field(alias="from")
    to: date
    frequency: Literal["week", "month", "year"]
    volume_metric: Literal["distance", "time"]
    algorithm_version: str
    coverage: AnalyticsCoverage
    missing_reason: str | None = None
    mileage: list[MileagePoint]
    records: list[PersonalBest]
    sport_distribution: list[DistributionRow]
    group_distribution: list[DistributionRow]
    climbs: list[ClimbSummary]
    streaks: StreakSummary
    calendar: list[CalendarPoint]
    seasons: list[SeasonPoint]
    achievements: list[AchievementRecord]
