"""Sync and rebuild job routes with local single-job coordination."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Query, Request

from opentrainer.api.deps import get_config
from opentrainer.api.schemas.settings import (
    AnalysisRebuildResponse,
    SyncActionResponse,
    SyncRequest,
    SyncStatusResponse,
)
from opentrainer.api.schemas.sync_jobs import (
    SyncJobListResponse,
    SyncJobResponse,
    SyncJobSubmitRequest,
)
from opentrainer.api.services.sync import (
    cancel_durable_sync_job,
    durable_job_detail,
    durable_job_list,
    execute_durable_sync_job,
    rebuild_action,
    resume_durable_sync_job,
    run_sync_action,
    submit_durable_sync_job,
    sync_status,
)

router = APIRouter(prefix="/api/v1", tags=["sync"])


@router.get("/sync/status", response_model=SyncStatusResponse)
def status(request: Request) -> dict:
    return sync_status(get_config(request))


@router.post("/sync/jobs", response_model=SyncJobResponse, status_code=202)
def submit_job(
    request: Request,
    payload: SyncJobSubmitRequest,
    background_tasks: BackgroundTasks,
) -> dict:
    config = get_config(request)
    job = submit_durable_sync_job(config, payload)
    background_tasks.add_task(execute_durable_sync_job, config, int(job["id"]))
    return job


@router.get("/sync/jobs", response_model=SyncJobListResponse)
def jobs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=500),
    status: Literal[
        "queued",
        "running",
        "success",
        "partial",
        "failed",
        "cancelled",
    ]
    | None = None,
) -> dict:
    return durable_job_list(get_config(request), limit=limit, status=status)


@router.get("/sync/jobs/{job_id}", response_model=SyncJobResponse)
def job_detail(request: Request, job_id: int) -> dict:
    return durable_job_detail(get_config(request), job_id)


@router.post(
    "/sync/jobs/{job_id}/cancel",
    response_model=SyncJobResponse,
    status_code=202,
)
def cancel_job(request: Request, job_id: int) -> dict:
    return cancel_durable_sync_job(get_config(request), job_id)


@router.post(
    "/sync/jobs/{job_id}/resume",
    response_model=SyncJobResponse,
    status_code=202,
)
def resume_job(
    request: Request,
    job_id: int,
    background_tasks: BackgroundTasks,
) -> dict:
    config = get_config(request)
    job = resume_durable_sync_job(config, job_id)
    background_tasks.add_task(execute_durable_sync_job, config, job_id)
    return job


@router.post("/sync/daily", response_model=SyncActionResponse, deprecated=True)
def daily(request: Request, payload: SyncRequest) -> dict:
    return run_sync_action(get_config(request), "daily", payload.limit)


@router.post(
    "/sync/backfill/{action}",
    response_model=SyncActionResponse,
    deprecated=True,
)
def backfill(request: Request, action: str, payload: SyncRequest) -> dict:
    if action not in {"streams", "zones", "lt", "rr"}:
        from opentrainer.api.errors import ApiError

        raise ApiError("invalid_sync_action", "Unsupported sync action.", status_code=400)
    return run_sync_action(get_config(request), action, payload.limit)


@router.post("/analysis/rebuild", response_model=AnalysisRebuildResponse)
def rebuild(
    request: Request,
    dry_run: bool = True,
    force: bool = False,
    as_of: date | None = None,
) -> dict:
    return rebuild_action(get_config(request), dry_run=dry_run, force=force, as_of=as_of)
