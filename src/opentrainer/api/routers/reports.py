"""Descriptive trend, histogram, and group-distribution routes."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from opentrainer.api.deps import get_config
from opentrainer.api.schemas.analytics import StatisticsResponse, WeeklyReportResponse
from opentrainer.api.schemas.reports import (
    AnovaRequest,
    AnovaResponse,
    GroupComparisonRequest,
    GroupComparisonResponse,
    HistogramRequest,
    HistogramResponse,
    ReportMetricRegistryResponse,
    TrendRequest,
    TrendResponse,
    WeeklyVolumeResponse,
)
from opentrainer.api.services.analytics import statistics, weekly_report
from opentrainer.api.services.reports import (
    anova,
    group_comparison,
    histogram,
    metric_registry,
    trend,
    weekly_volume,
)

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])
OptionalAsOfDate = Annotated[date | None, Query(alias="as_of")]
RequiredFromDate = Annotated[date, Query(alias="from")]
RequiredToDate = Annotated[date, Query(alias="to")]


@router.get("/metrics", response_model=ReportMetricRegistryResponse)
def report_metrics() -> dict:
    return metric_registry()


@router.post("/trend", response_model=TrendResponse)
def report_trend(request: Request, payload: TrendRequest) -> dict:
    return trend(get_config(request), payload)


@router.post("/histogram", response_model=HistogramResponse)
def report_histogram(request: Request, payload: HistogramRequest) -> dict:
    return histogram(get_config(request), payload)


@router.post("/group-comparison", response_model=GroupComparisonResponse)
def report_group_comparison(
    request: Request, payload: GroupComparisonRequest
) -> dict:
    return group_comparison(get_config(request), payload)


@router.post(
    "/anova",
    response_model=AnovaResponse,
    deprecated=True,
    summary="Deprecated descriptive group-comparison alias",
)
def report_anova(request: Request, payload: AnovaRequest) -> dict:
    return anova(get_config(request), payload)


@router.get("/weekly-volume", response_model=WeeklyVolumeResponse)
def report_weekly_volume(
    request: Request,
    weeks: Annotated[int, Query(ge=4, le=52)] = 12,
    as_of: OptionalAsOfDate = None,
) -> dict:
    """Per-week totals split by sport group, including weeks with no training.

    Load, distance and duration all come back together so the reader can switch
    units without a round trip. Weeks follow the athlete's first-day-of-week
    preference.
    """
    resolved_as_of = as_of or datetime.now().astimezone().date()
    return weekly_volume(get_config(request), weeks_back=weeks, as_of=resolved_as_of)


@router.get("/weekly", response_model=WeeklyReportResponse)
def report_weekly(
    request: Request,
    weeks: int = Query(default=16, ge=1, le=52),
    as_of: OptionalAsOfDate = None,
) -> dict:
    resolved_as_of = as_of or datetime.now().astimezone().date()
    return weekly_report(get_config(request), weeks=weeks, as_of=resolved_as_of)


@router.get("/statistics", response_model=StatisticsResponse)
def report_statistics(
    request: Request,
    from_date: RequiredFromDate,
    to_date: RequiredToDate,
    frequency: Literal["week", "month", "year"] = "week",
    volume_metric: Literal["distance", "time"] = "distance",
) -> dict:
    return statistics(
        get_config(request),
        from_date=from_date,
        to_date=to_date,
        frequency=frequency,
        volume_metric=volume_metric,
    )
