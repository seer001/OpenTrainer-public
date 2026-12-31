"""Activity Data Browser and calendar endpoints."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from opentrainer.api.deps import get_config
from opentrainer.api.errors import ApiError
from opentrainer.api.repositories.activities import (
    ActivityFilters,
    activity_calendar,
    list_activities,
)
from opentrainer.api.repositories.activity_detail import (
    get_activity,
    get_laps,
    get_route,
    get_streams,
    get_zones,
    replace_equipment,
    replace_tags,
    update_annotation,
)
from opentrainer.api.repositories.manual_activities import create_manual_activity
from opentrainer.api.schemas.activities import (
    ActivityAnnotationPatch,
    ActivityAnnotationResource,
    ActivityCalendarResponse,
    ActivityIntensityResponse,
    ActivityListItem,
    ActivityListResponse,
    AutoSplitsResponse,
    EquipmentReplacement,
    EquipmentReplacementResponse,
    LapsResponse,
    ManualActivityPayload,
    ManualActivityResponse,
    RouteResponse,
    StreamsResponse,
    TagReplacement,
    TagReplacementResponse,
    ZonesResponse,
)
from opentrainer.api.services.activity_intensity import get_activity_intensity
from opentrainer.api.services.exports import (
    export_activities_csv,
    export_activity,
    export_health_csv,
)
from opentrainer.api.services.recovery import auto_splits

router = APIRouter(prefix="/api/v1", tags=["activities"])

OptionalFromDate = Annotated[date | None, Query(alias="from")]
OptionalToDate = Annotated[date | None, Query(alias="to")]
RequiredFromDate = Annotated[date, Query(alias="from")]
RequiredToDate = Annotated[date, Query(alias="to")]
OptionalZoneType = Annotated[str | None, Query()]
OptionalSeries = Annotated[list[str] | None, Query()]
MaxPoints = Annotated[int, Query(ge=2, le=2000)]


def _sports_param(sports: list[str] | None) -> tuple[str, ...]:
    if not sports:
        return ()
    values = [value.strip() for entry in sports for value in entry.split(",")]
    return tuple(value for value in values if value)


def _values_param(values: list[str] | None) -> tuple[str, ...]:
    return _sports_param(values)


@router.get("/activities", response_model=ActivityListResponse)
def activities(
    request: Request,
    from_date: OptionalFromDate = None,
    to_date: OptionalToDate = None,
    sports: Annotated[list[str] | None, Query()] = None,
    tag: Annotated[str | None, Query()] = None,
    activity_types: Annotated[list[str] | None, Query()] = None,
    tags: Annotated[list[str] | None, Query()] = None,
    equipment: Annotated[list[str] | None, Query()] = None,
    distance_min_m: Annotated[float | None, Query()] = None,
    distance_max_m: Annotated[float | None, Query()] = None,
    load_min: Annotated[float | None, Query()] = None,
    load_max: Annotated[float | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
    include_excluded: Annotated[bool, Query()] = False,
    sort: Annotated[str, Query()] = "date_desc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict:
    filters = ActivityFilters(
        from_date=from_date,
        to_date=to_date,
        sports=_sports_param(sports),
        tag=tag,
        activity_types=_values_param(activity_types),
        tags=_values_param(tags),
        equipment=_values_param(equipment),
        distance_min_m=distance_min_m,
        distance_max_m=distance_max_m,
        load_min=load_min,
        load_max=load_max,
        search=search,
        include_excluded=include_excluded,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return list_activities(get_config(request), filters)


@router.post("/activities", response_model=ManualActivityResponse, status_code=201)
def create_activity(request: Request, payload: ManualActivityPayload) -> dict:
    """Record an activity by hand, for sessions no device captured."""
    return create_manual_activity(get_config(request), payload.model_dump(exclude_unset=True))


@router.get("/activities/calendar", response_model=ActivityCalendarResponse)
def activities_calendar(
    request: Request,
    from_date: RequiredFromDate,
    to_date: RequiredToDate,
    plan_id: Annotated[int | None, Query(ge=1)] = None,
) -> dict:
    return activity_calendar(
        get_config(request),
        from_date,
        to_date,
        plan_id=plan_id,
    )


@router.get("/activities/export.csv", include_in_schema=True)
def activities_export_csv(request: Request) -> Response:
    return Response(
        content=export_activities_csv(get_config(request)),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="activities.csv"'},
    )


@router.get("/health/export.csv", include_in_schema=True)
def health_export_csv(request: Request) -> Response:
    return Response(
        content=export_health_csv(get_config(request)),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="health.csv"'},
    )


def _activity_or_error(request: Request, activity_id: int) -> dict:
    item = get_activity(get_config(request), activity_id)
    if item is None:
        raise ApiError(
            "activity_not_found",
            "Activity was not found.",
            status_code=404,
            details={"activity_id": activity_id},
        )
    return item


@router.get("/activities/{activity_id}", response_model=ActivityListItem)
def activity_detail(request: Request, activity_id: int) -> dict:
    return _activity_or_error(request, activity_id)


@router.get("/activities/{activity_id}/laps", response_model=LapsResponse)
def activity_laps(
    request: Request,
    activity_id: int,
    raw: Annotated[bool, Query()] = False,
) -> dict:
    return get_laps(get_config(request), activity_id, raw=raw)


@router.get("/activities/{activity_id}/splits", response_model=AutoSplitsResponse)
def activity_auto_splits(
    request: Request,
    activity_id: int,
    km: Annotated[float, Query(gt=0, le=42.2)] = 1.0,
) -> dict:
    """Even splits from the record stream, independent of where laps fell."""
    return auto_splits(get_config(request), activity_id, km)


@router.get("/activities/{activity_id}/zones", response_model=ZonesResponse)
def activity_zones(
    request: Request,
    activity_id: int,
    zone_type: OptionalZoneType = None,
) -> dict:
    return get_zones(get_config(request), activity_id, zone_type)


@router.get(
    "/activities/{activity_id}/intensity",
    response_model=ActivityIntensityResponse,
)
def activity_intensity(
    request: Request,
    activity_id: int,
    max_points: MaxPoints = 2000,
) -> dict:
    return get_activity_intensity(
        get_config(request),
        activity_id,
        max_points=max_points,
    )


@router.get("/activities/{activity_id}/route", response_model=RouteResponse)
def activity_route(
    request: Request,
    activity_id: int,
    max_points: MaxPoints = 2000,
) -> dict:
    return get_route(get_config(request), activity_id, max_points)


@router.get("/activities/{activity_id}/streams", response_model=StreamsResponse)
def activity_streams(
    request: Request,
    activity_id: int,
    series: OptionalSeries = None,
    max_points: MaxPoints = 2000,
) -> dict:
    return get_streams(get_config(request), activity_id, series, max_points)


@router.get("/activities/{activity_id}/export/{file_format}", include_in_schema=True)
def activity_export(request: Request, activity_id: int, file_format: str) -> Response:
    content, media_type, filename = export_activity(get_config(request), activity_id, file_format)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.patch("/activities/{activity_id}/annotation", response_model=ActivityAnnotationResource)
def activity_annotation(
    request: Request, activity_id: int, payload: ActivityAnnotationPatch
) -> dict:
    patch = payload.model_dump(exclude_unset=True, exclude={"expected_version"})
    return update_annotation(get_config(request), activity_id, payload.expected_version, patch)


@router.put("/activities/{activity_id}/tags", response_model=TagReplacementResponse)
def activity_tags(request: Request, activity_id: int, payload: TagReplacement) -> dict:
    return replace_tags(get_config(request), activity_id, payload.tag_ids)


@router.put(
    "/activities/{activity_id}/equipment",
    response_model=EquipmentReplacementResponse,
)
def activity_equipment(request: Request, activity_id: int, payload: EquipmentReplacement) -> dict:
    return replace_equipment(get_config(request), activity_id, payload.equipment_ids)
