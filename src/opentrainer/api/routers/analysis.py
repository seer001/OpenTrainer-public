"""Dashboard, performance, and recovery API routes."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, Response

from opentrainer.analysis import db
from opentrainer.api.deps import get_config
from opentrainer.api.errors import ApiError
from opentrainer.api.repositories.analysis import (
    create_health_event,
    delete_health_event,
    get_daily_note,
    update_health_event,
)
from opentrainer.api.schemas.activities import (
    BodyMeasurement,
    BodyMeasurementListResponse,
    BodyMeasurementPayload,
    DailyNotePayload,
    DailyNoteResponse,
    DashboardPanelId,
    DashboardPanelResponse,
    DashboardResponse,
    HealthEventPatch,
    HealthEventPayload,
    HealthEventResource,
    IntradayResponse,
    PerformanceCurveResponse,
    PerformanceShapeResponse,
    PrognosisResponse,
    RaceDeleteResponse,
    RaceListResponse,
    RacePayload,
    RaceResource,
    RecoveryHistoryResponse,
    RecoveryResponse,
)
from opentrainer.api.schemas.analytics import (
    CyclingResponse,
    PerformanceFitnessResponse,
    PerformanceLoadResponse,
    RunningFormResponse,
    ThresholdsResponse,
)
from opentrainer.api.services.analysis import (
    dashboard,
    dashboard_panel,
    performance_curves,
    performance_shape,
    prognosis,
    recovery,
    recovery_history,
)
from opentrainer.api.services.analytics import (
    performance_cycling,
    performance_fitness,
    performance_load,
    performance_running_form,
    performance_thresholds,
)
from opentrainer.api.services.recovery import (
    body_measurements,
    create_race,
    delete_body_measurement,
    delete_race,
    intraday,
    latest_intraday_day,
    list_races,
    upsert_body_measurement,
)

router = APIRouter(prefix="/api/v1", tags=["analysis"])

OptionalFromDate = Annotated[date | None, Query(alias="from")]
OptionalToDate = Annotated[date | None, Query(alias="to")]
RequiredFromDate = Annotated[date, Query(alias="from")]
# Module-level aliases rather than Query() in the signature, matching the rest
# of this router and keeping ruff's B008 satisfied.
IntradayDay = Annotated[date | None, Query(alias="date")]
IntradaySeriesNames = Annotated[str | None, Query()]
RequiredToDate = Annotated[date, Query(alias="to")]
OptionalRecoveryDate = Annotated[date | None, Query(alias="date")]
OptionalAsOfDate = Annotated[date | None, Query(alias="as_of")]
Days = Annotated[int, Query(ge=1, le=730)]


@router.get("/dashboard", response_model=DashboardResponse)
def dashboard_endpoint(
    request: Request,
    from_date: OptionalFromDate = None,
    to_date: OptionalToDate = None,
) -> dict[str, Any]:
    return dashboard(get_config(request), from_date, to_date)


@router.get("/dashboard/panels/{panel_id}", response_model=DashboardPanelResponse)
def dashboard_panel_endpoint(
    request: Request,
    panel_id: DashboardPanelId,
    from_date: OptionalFromDate = None,
    to_date: OptionalToDate = None,
) -> dict[str, Any]:
    return dashboard_panel(get_config(request), panel_id, from_date, to_date)


@router.get("/performance/shape", response_model=PerformanceShapeResponse)
def performance_shape_endpoint(
    request: Request, days: Days = 90, as_of: OptionalAsOfDate = None
) -> dict[str, Any]:
    return performance_shape(get_config(request), days, as_of)


@router.get("/performance/prognosis", response_model=PrognosisResponse)
def prognosis_endpoint(request: Request, as_of: OptionalAsOfDate = None) -> dict[str, Any]:
    return prognosis(get_config(request), as_of)


@router.get("/performance/curves", response_model=PerformanceCurveResponse)
def performance_curves_endpoint(
    request: Request,
    metric: str = Query(...),
    days: Days = 90,
    as_of: OptionalAsOfDate = None,
) -> dict[str, Any]:
    return performance_curves(get_config(request), metric, days, as_of)


@router.get("/performance/load", response_model=PerformanceLoadResponse)
def performance_load_endpoint(
    request: Request,
    days: Days = 90,
    as_of: OptionalAsOfDate = None,
) -> dict[str, Any]:
    resolved_as_of = as_of or datetime.now().astimezone().date()
    return performance_load(get_config(request), days=days, as_of=resolved_as_of)


@router.get("/performance/fitness", response_model=PerformanceFitnessResponse)
def performance_fitness_endpoint(
    request: Request,
    days: Days = 90,
    as_of: OptionalAsOfDate = None,
) -> dict[str, Any]:
    resolved_as_of = as_of or datetime.now().astimezone().date()
    return performance_fitness(get_config(request), days=days, as_of=resolved_as_of)


@router.get("/performance/running-form", response_model=RunningFormResponse)
def performance_running_form_endpoint(
    request: Request,
    days: Days = 90,
    as_of: OptionalAsOfDate = None,
) -> dict[str, Any]:
    resolved_as_of = as_of or datetime.now().astimezone().date()
    return performance_running_form(get_config(request), days=days, as_of=resolved_as_of)


@router.get("/performance/thresholds", response_model=ThresholdsResponse)
def performance_thresholds_endpoint(
    request: Request,
    days: Days = 365,
    as_of: OptionalAsOfDate = None,
) -> dict[str, Any]:
    resolved_as_of = as_of or datetime.now().astimezone().date()
    return performance_thresholds(get_config(request), days=days, as_of=resolved_as_of)


@router.get("/performance/cycling", response_model=CyclingResponse)
def performance_cycling_endpoint(
    request: Request,
    days: Days = 180,
    as_of: OptionalAsOfDate = None,
) -> dict[str, Any]:
    resolved_as_of = as_of or datetime.now().astimezone().date()
    return performance_cycling(get_config(request), days=days, as_of=resolved_as_of)


@router.get("/recovery", response_model=RecoveryResponse)
def recovery_endpoint(
    request: Request, recovery_date: OptionalRecoveryDate = None
) -> dict[str, Any]:
    config = get_config(request)
    if recovery_date is None:
        data = dashboard(config)
        recovery_date = date.fromisoformat(data["to"])
    return recovery(config, recovery_date)


@router.get("/recovery/history", response_model=RecoveryHistoryResponse)
def recovery_history_endpoint(
    request: Request,
    from_date: RequiredFromDate,
    to_date: RequiredToDate,
) -> dict[str, Any]:
    return recovery_history(get_config(request), from_date, to_date)


@router.get("/races", response_model=RaceListResponse)
def races_endpoint(request: Request) -> dict[str, Any]:
    return list_races(get_config(request))


@router.post("/races", response_model=RaceResource, status_code=201)
def create_race_endpoint(request: Request, payload: RacePayload) -> dict[str, Any]:
    return create_race(get_config(request), payload.model_dump(exclude_unset=False))


@router.delete("/races/{race_id}", response_model=RaceDeleteResponse)
def delete_race_endpoint(request: Request, race_id: int) -> dict[str, Any]:
    return delete_race(get_config(request), race_id)


@router.get("/wellness/intraday", response_model=IntradayResponse)
def intraday_endpoint(
    request: Request,
    day: IntradayDay = None,
    series: IntradaySeriesNames = None,
) -> dict[str, Any]:
    """A day of continuous samples. Defaults to the newest day with analysis."""
    config = get_config(request)
    if day is None:
        # The newest day with samples, not today: before the 05:30 sync there
        # are none for today, and an empty chart would look like missing data.
        day = latest_intraday_day(config) or date.fromisoformat(dashboard(config)["to"])
    names = tuple(part for part in (series or "").split(",") if part.strip()) or None
    return intraday(config, day, names)


@router.put("/recovery/notes/{note_date}", response_model=DailyNoteResponse)
def recovery_note_endpoint(
    request: Request, note_date: date, payload: DailyNotePayload
) -> dict[str, Any]:
    config = get_config(request)
    row = payload.model_dump(exclude_unset=True)
    row["date"] = note_date.isoformat()
    row["updated_at"] = datetime.now().astimezone().isoformat()
    db.upsert_daily_note(config, row)
    saved = get_daily_note(config, note_date)
    assert saved is not None
    return saved


@router.get("/body/measurements", response_model=BodyMeasurementListResponse)
def body_measurements_endpoint(
    request: Request, from_date: RequiredFromDate, to_date: RequiredToDate
) -> dict[str, Any]:
    return body_measurements(get_config(request), from_date, to_date)


@router.put("/body/measurements/{measured_on}", response_model=BodyMeasurement)
def body_measurement_upsert_endpoint(
    request: Request, measured_on: date, payload: BodyMeasurementPayload
) -> dict[str, Any]:
    return upsert_body_measurement(
        get_config(request), measured_on, payload.model_dump(exclude_unset=True)
    )


@router.delete("/body/measurements/{measured_on}", status_code=204)
def body_measurement_delete_endpoint(request: Request, measured_on: date) -> Response:
    delete_body_measurement(get_config(request), measured_on)
    return Response(status_code=204)


@router.post("/recovery/events", response_model=HealthEventResource)
def recovery_event_create_endpoint(request: Request, payload: HealthEventPayload) -> dict[str, Any]:
    if payload.end_date is not None and payload.end_date < payload.start_date:
        raise ApiError(
            "invalid_health_event", "Event end date precedes start date.", status_code=400
        )
    data = payload.model_dump()
    data["start_date"] = payload.start_date.isoformat()
    data["end_date"] = payload.end_date.isoformat() if payload.end_date else None
    return create_health_event(get_config(request), data)


@router.patch("/recovery/events/{event_id}", response_model=HealthEventResource)
def recovery_event_patch_endpoint(
    request: Request, event_id: int, payload: HealthEventPatch
) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    for field in ("start_date", "end_date"):
        value = data.get(field)
        if value is not None:
            data[field] = value.isoformat()
    return update_health_event(get_config(request), event_id, data)


@router.delete("/recovery/events/{event_id}", status_code=204)
def recovery_event_delete_endpoint(request: Request, event_id: int) -> Response:
    delete_health_event(get_config(request), event_id)
    return Response(status_code=204)
