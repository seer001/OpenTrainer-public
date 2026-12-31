"""Planning preview, lifecycle, calendar, and analysis operations."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, status

from opentrainer.api.deps import get_config
from opentrainer.api.repositories.common import require_api_schema
from opentrainer.api.schemas.planning import (
    InjuryReportRequest,
    InjuryStatusResponse,
    PlanningAdaptationAcceptResponse,
    PlanningAdaptationClearResponse,
    PlanningAdaptationResponse,
    PlanningAdherenceResponse,
    PlanningCalendarResponse,
    PlanningDraftRequest,
    PlanningFeasibility,
    PlanningHistoryResponse,
    PlanningMatchRequest,
    PlanningMatchResponse,
    PlanningMenuResponse,
    PlanningPlanDetailResponse,
    PlanningPlanMutationResponse,
    PlanningPlansResponse,
    PlanningPreviewResponse,
    PlanningReadinessResponse,
    RoutineAdoptRequest,
    RoutineDeleteResponse,
    RoutineHistoryResponse,
    RoutineMatchRequest,
    RoutineMenuResponse,
    RoutineSessionResponse,
    RoutineSport,
)
from opentrainer.api.services.planning import (
    accept_adaptation as accept_adaptation_service,
)
from opentrainer.api.services.planning import (
    activate_plan,
    adaptation_preview,
    archive_plan,
    confirm_match,
    create_draft_plan,
    delete_draft_plan,
    get_plan,
    list_plans,
    plan_adherence,
    plan_feasibility,
    plan_history,
    plan_menu,
    planning_calendar,
    planning_readiness,
    preview_plan,
)
from opentrainer.api.services.planning import (
    clear_adaptation as clear_adaptation_service,
)
from opentrainer.api.services.planning import (
    injury_status as injury_status_service,
)
from opentrainer.api.services.planning import (
    report_injury as report_injury_service,
)
from opentrainer.api.services.routine import (
    adopt_routine_session,
    drop_routine_session,
    match_routine_session,
    routine_history,
    routine_menu,
)
from opentrainer.config import Config

router = APIRouter(prefix="/api/v1/planning", tags=["planning"])
RequiredFrom = Annotated[date, Query(alias="from")]
RequiredTo = Annotated[date, Query(alias="to")]
OptionalAsOf = Annotated[date | None, Query(alias="as_of")]


def _planning_config(request: Request) -> Config:
    config = get_config(request)
    require_api_schema(config)
    return config


@router.get("/plans", response_model=PlanningPlansResponse)
def plans(request: Request) -> dict[str, Any]:
    return list_plans(_planning_config(request))


@router.post("/plans/preview", response_model=PlanningPreviewResponse)
def plan_preview(
    request: Request,
    payload: PlanningDraftRequest,
    as_of: OptionalAsOf = None,
) -> dict[str, Any]:
    return preview_plan(_planning_config(request), payload, as_of=as_of)


@router.post(
    "/plans",
    response_model=PlanningPlanMutationResponse,
    status_code=status.HTTP_201_CREATED,
)
def save_draft(request: Request, payload: PlanningDraftRequest) -> dict[str, Any]:
    return create_draft_plan(_planning_config(request), payload)


@router.get("/plans/{plan_id}", response_model=PlanningPlanDetailResponse)
def plan_detail(request: Request, plan_id: int) -> dict[str, Any]:
    return get_plan(_planning_config(request), plan_id)


@router.post(
    "/plans/{plan_id}/activate",
    response_model=PlanningPlanMutationResponse,
)
def activate(request: Request, plan_id: int) -> dict[str, Any]:
    return activate_plan(_planning_config(request), plan_id)


@router.post(
    "/plans/{plan_id}/archive",
    response_model=PlanningPlanMutationResponse,
)
def archive(request: Request, plan_id: int) -> dict[str, Any]:
    return archive_plan(_planning_config(request), plan_id)


@router.delete(
    "/plans/{plan_id}",
    response_model=PlanningPlanMutationResponse,
)
def delete_draft(request: Request, plan_id: int) -> dict[str, Any]:
    return delete_draft_plan(_planning_config(request), plan_id)


@router.get(
    "/plans/{plan_id}/feasibility",
    response_model=PlanningFeasibility,
)
def feasibility(
    request: Request,
    plan_id: int,
    as_of: OptionalAsOf = None,
) -> dict[str, Any]:
    return plan_feasibility(
        _planning_config(request),
        plan_id,
        as_of=as_of or date.today(),
    )


@router.get("/plans/{plan_id}/menu", response_model=PlanningMenuResponse)
def menu(
    request: Request,
    plan_id: int,
    as_of: OptionalAsOf = None,
    days: Annotated[int, Query(ge=1, le=28)] = 14,
) -> dict[str, Any]:
    return plan_menu(
        _planning_config(request),
        plan_id,
        as_of=as_of or date.today(),
        days=days,
    )


@router.get(
    "/plans/{plan_id}/adaptation",
    response_model=PlanningAdaptationResponse,
)
def adaptation(
    request: Request,
    plan_id: int,
    as_of: OptionalAsOf = None,
    days: Annotated[int, Query(ge=1, le=28)] = 14,
) -> dict[str, Any]:
    return adaptation_preview(
        _planning_config(request),
        plan_id,
        as_of=as_of or date.today(),
        days=days,
    )


@router.post(
    "/plans/{plan_id}/adaptation/accept",
    response_model=PlanningAdaptationAcceptResponse,
)
def accept_adaptation(
    request: Request,
    plan_id: int,
    as_of: OptionalAsOf = None,
    days: Annotated[int, Query(ge=1, le=28)] = 14,
) -> dict[str, Any]:
    """Persist the current adjustment so the athlete's menu stops moving."""
    return accept_adaptation_service(
        _planning_config(request),
        plan_id,
        as_of=as_of or date.today(),
        days=days,
    )


@router.delete(
    "/plans/{plan_id}/adaptation",
    response_model=PlanningAdaptationClearResponse,
)
def clear_adaptation(request: Request, plan_id: int) -> dict[str, Any]:
    """Undo accepted adjustments, restoring the plan's original sessions."""
    return clear_adaptation_service(_planning_config(request), plan_id)


@router.get(
    "/plans/{plan_id}/adherence",
    response_model=PlanningAdherenceResponse,
)
def adherence(
    request: Request,
    plan_id: int,
    as_of: OptionalAsOf = None,
) -> dict[str, Any]:
    return plan_adherence(
        _planning_config(request),
        plan_id,
        as_of=as_of or date.today(),
    )


@router.get("/plans/{plan_id}/history", response_model=PlanningHistoryResponse)
def history(request: Request, plan_id: int) -> dict[str, Any]:
    return plan_history(_planning_config(request), plan_id)


@router.get("/injury", response_model=InjuryStatusResponse)
def injury_status(
    request: Request,
    plan_id: Annotated[int | None, Query()] = None,
    as_of: OptionalAsOf = None,
) -> dict[str, Any]:
    """What the athlete reported, and what the scheduler will now refuse."""
    return injury_status_service(
        _planning_config(request), plan_id=plan_id, as_of=as_of or date.today()
    )


@router.post("/injury", response_model=InjuryStatusResponse)
def report_injury(
    request: Request,
    payload: InjuryReportRequest,
    as_of: OptionalAsOf = None,
) -> dict[str, Any]:
    """Report an injury state. Returns the constraint it produces immediately."""
    return report_injury_service(
        _planning_config(request), payload, as_of=as_of or date.today()
    )


@router.get("/readiness", response_model=PlanningReadinessResponse)
def readiness(request: Request, as_of: OptionalAsOf = None) -> dict[str, Any]:
    return planning_readiness(_planning_config(request), as_of=as_of or date.today())


@router.get("/calendar", response_model=PlanningCalendarResponse)
def calendar(
    request: Request,
    from_date: RequiredFrom,
    to_date: RequiredTo,
    plan_id: Annotated[int | None, Query(ge=1)] = None,
) -> dict[str, Any]:
    return planning_calendar(
        _planning_config(request),
        from_date,
        to_date,
        plan_id=plan_id,
    )


@router.post(
    "/matches/{workout_id}",
    response_model=PlanningMatchResponse,
)
def match(
    request: Request,
    workout_id: int,
    payload: PlanningMatchRequest,
) -> dict[str, Any]:
    return confirm_match(
        _planning_config(request),
        workout_id,
        payload.activity_id,
        payload.confirmed,
    )


@router.get("/routine", response_model=RoutineMenuResponse)
def routine(
    request: Request,
    as_of: OptionalAsOf = None,
    days: Annotated[int, Query(ge=1, le=28)] = 14,
    sport: Annotated[RoutineSport | None, Query()] = None,
) -> dict[str, Any]:
    """The next fortnight for an athlete with no goal race.

    Recomputed on every call and owns no rows: it says where training is heading,
    not what has been committed to. `POST /routine/adopt` is the commitment.
    """
    return routine_menu(
        _planning_config(request),
        as_of=as_of or date.today(),
        days=days,
        sport=sport,
    )


@router.get("/routine/history", response_model=RoutineHistoryResponse)
def routine_sessions(
    request: Request,
    before: Annotated[date | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
) -> dict[str, Any]:
    """Sessions the athlete adopted, each with the completion its activity implies.

    Unbounded unless `before` is given: a session adopted for tomorrow is still an
    adoption, and hiding it made the menu and this list contradict each other.
    """
    return routine_history(
        _planning_config(request), before=before, limit=limit, as_of=date.today()
    )


@router.post(
    "/routine/adopt",
    response_model=RoutineSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def adopt_routine(
    request: Request,
    payload: RoutineAdoptRequest,
    as_of: OptionalAsOf = None,
) -> dict[str, Any]:
    """Commit to one day of the routine; the prescription is recomputed here."""
    return adopt_routine_session(
        _planning_config(request),
        payload.date,
        as_of=as_of or date.today(),
        days=payload.days,
    )


@router.delete("/routine/{routine_id}", response_model=RoutineDeleteResponse)
def drop_routine(request: Request, routine_id: int) -> dict[str, Any]:
    return drop_routine_session(_planning_config(request), routine_id)


@router.post("/routine/{routine_id}/match", response_model=RoutineSessionResponse)
def match_routine(
    request: Request,
    routine_id: int,
    payload: RoutineMatchRequest,
) -> dict[str, Any]:
    """Link the activity that realized an adopted session, or unlink it."""
    return match_routine_session(
        _planning_config(request),
        routine_id,
        payload.activity_id,
        payload.confirmed,
    )
