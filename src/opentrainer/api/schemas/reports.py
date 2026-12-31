"""Request and response contracts for descriptive report endpoints."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from opentrainer.api.schemas.analytics import AnalyticsCoverage


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    metric: str
    group: str = "all"
    from_date: date | None = Field(default=None, alias="from")
    to_date: date | None = Field(default=None, alias="to")


class TrendRequest(ReportRequest):
    bucket: Literal["day", "week", "month", "year"] = "week"
    slope_unit: Literal["per_bucket", "per_day"] = "per_bucket"


class HistogramRequest(ReportRequest):
    bins: int | None = Field(default=None, ge=2, le=50)
    hide_empty: bool = False


class AnovaRequest(ReportRequest):
    groups: list[str] | None = None
    group_by: str = "sport_group"


class GroupComparisonRequest(AnovaRequest):
    """Canonical descriptive-comparison request (no inferential ANOVA claim)."""


class ReportMetricSpec(BaseModel):
    name: str
    unit: str
    aggregation: str
    valid_groups: list[str]


class ReportMetricRegistryResponse(BaseModel):
    items: list[ReportMetricSpec]


class ReportPoint(BaseModel):
    # The date the period starts on for day/week buckets, "YYYY-MM" for months,
    # "YYYY" for years. Weeks are keyed by their start date rather than by an
    # ISO week number, which is only defined against Monday.
    bucket: str
    start: date | None = None
    end: date | None = None
    value: float | None = None
    count: int
    median: float | None = None
    p10: float | None = None
    p90: float | None = None


class ReportTrendSummary(BaseModel):
    direction: Literal["up", "down", "flat", "unknown"]
    slope: float | None = None
    slope_unit: Literal["per_bucket", "per_day"] | None = None
    reason: str | None = None


class ReportQuality(BaseModel):
    sample_count: int
    bucket_count: int | None = None
    group_count: int | None = None
    level: Literal["sufficient", "insufficient"] | None = None


class TrendResponse(BaseModel):
    metric: str
    unit: str
    aggregation: str
    group: str
    bucket: str
    week_start: Literal["monday", "sunday"] = "monday"
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    points: list[ReportPoint]
    median: float | None = None
    p10: float | None = None
    p90: float | None = None
    trend: ReportTrendSummary
    quality: ReportQuality
    coverage: AnalyticsCoverage
    algorithm_version: str
    missing_reason: str | None = None


class HistogramBucket(BaseModel):
    bucket: str
    lower: float
    upper: float
    value: float | None = None
    count: int
    minimum: float | None = None
    maximum: float | None = None


class HistogramResponse(BaseModel):
    metric: str
    unit: str
    aggregation: str
    group: str
    bin_method: str
    bucket_count: int
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    buckets: list[HistogramBucket]
    quality: ReportQuality
    coverage: AnalyticsCoverage
    algorithm_version: str
    missing_reason: str | None = None


class AnovaGroupStats(BaseModel):
    group: str
    count: int
    minimum: float | None = None
    q1: float | None = None
    median: float | None = None
    q3: float | None = None
    maximum: float | None = None
    mean: float | None = None
    p10: float | None = None
    p90: float | None = None


class AnovaResponse(BaseModel):
    metric: str
    unit: str
    aggregation: str
    group_by: str
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    groups: list[AnovaGroupStats]
    note: str
    quality: ReportQuality
    coverage: AnalyticsCoverage
    algorithm_version: str
    missing_reason: str | None = None


class GroupComparisonResponse(AnovaResponse):
    """Canonical quartile/whisker response for descriptive comparison."""


class WeeklyVolumePoint(BaseModel):
    """One calendar week of totals, split by sport group."""

    bucket: str
    start: date
    end: date
    # True for the week still in progress: its bar is short because the week is
    # not over, not because training dropped.
    partial: bool = False
    count: int
    totals: dict[str, float] = Field(default_factory=dict)
    by_group: dict[str, dict[str, float]] = Field(default_factory=dict)
    count_by_group: dict[str, int] = Field(default_factory=dict)


class WeeklyVolumeMetric(BaseModel):
    name: str
    unit: str
    aggregation: str


class WeeklyVolumeResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    weeks: int
    week_start: Literal["monday", "sunday"]
    from_: date = Field(alias="from")
    to: date
    # Every metric is returned together: they come from the same rows, and
    # switching units should not cost a round trip.
    metrics: list[WeeklyVolumeMetric]
    # Only the sport groups this athlete trained in the window.
    groups: list[str]
    points: list[WeeklyVolumePoint]
    trends: dict[str, ReportTrendSummary]
    quality: ReportQuality
    coverage: dict[str, AnalyticsCoverage]
    algorithm_version: str
    missing_reason: str | None = None
