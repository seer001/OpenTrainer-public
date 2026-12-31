"""Single-process coordination around existing sync and rebuild adapters."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

from opentrainer.analysis import db
from opentrainer.analysis import sync_adapter as _sync
from opentrainer.analysis.rebuild import (
    AnalysisSourceChanged,
    HistoricalRebuildRejected,
    run_rebuild,
)
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.analysis import get_analysis_freshness
from opentrainer.api.schemas.sync_jobs import SyncJobSubmitRequest
from opentrainer.config import Config
from opentrainer.db.coordination import CoordinationBusy, maintenance_lock
from opentrainer.db.migrate import (
    ApplicationUpgradeRequired,
    SchemaUpgradeRequired,
    require_current_schema,
)
from opentrainer.sync.jobs import (
    append_job_items,
    get_job,
    list_jobs,
    request_cancel,
    resume_job,
    run_job,
    submit_job,
)

_ACTIVITY_COMPONENT_DOMAINS = {
    "activity_records": "records",
    "activity_laps": "laps",
    "activity_zones": "zones",
}


class JobCoordinator:
    def __init__(self) -> None:
        self._lock = threading.Lock()

    def try_begin(self) -> bool:
        return self._lock.acquire(blocking=False)

    def finish(self) -> None:
        if self._lock.locked():
            self._lock.release()

    @property
    def active(self) -> bool:
        return self._lock.locked()


job_coordinator = JobCoordinator()


def _require_schema(config: Config) -> None:
    try:
        require_current_schema(config.db_path)
    except (SchemaUpgradeRequired, ApplicationUpgradeRequired) as exc:
        older = isinstance(exc, SchemaUpgradeRequired)
        raise ApiError(
            "schema_upgrade_required" if older else "application_upgrade_required",
            (
                "The database schema must be upgraded before this operation."
                if older
                else "This application build is older than the database schema."
            ),
            status_code=409,
            details={
                "current_schema_version": exc.current_schema_version,
                "required_schema_version": exc.required_schema_version,
            },
        ) from exc


def sync_status(config: Config) -> dict[str, Any]:
    return ensure_json_safe({**db.load_last_sync(config), "job_active": job_coordinator.active})


def run_sync_action(config: Config, key: str, limit: int) -> dict[str, Any]:
    _require_schema(config)
    if not job_coordinator.try_begin():
        raise ApiError(
            "job_conflict",
            "Another sync or rebuild job is already running.",
            status_code=409,
        )
    try:
        try:
            with maintenance_lock(config.db_path):
                api, reason = _sync.login_or_reason(config)
                if api is None:
                    return ensure_json_safe(
                        {
                            "status": "blocked",
                            "ok": False,
                            "items": 0,
                            "error": reason,
                            "errors": [],
                            "summary": "sync_login_required",
                        }
                    )
                result = _sync.run_action(api, config, key, limit=limit)
                return ensure_json_safe(
                    {
                        "status": result.status,
                        "ok": result.ok,
                        "items": result.items,
                        "error": result.error,
                        "errors": result.errors or [],
                        "summary": result.summary,
                    }
                )
        except CoordinationBusy as exc:
            raise ApiError(
                "job_conflict",
                "Another sync, rebuild, or database upgrade owns the maintenance lock.",
                status_code=409,
            ) from exc
    finally:
        job_coordinator.finish()


def rebuild_action(
    config: Config, *, dry_run: bool = True, force: bool = False, as_of: date | None = None
) -> dict[str, Any]:
    _require_schema(config)
    if not job_coordinator.try_begin():
        raise ApiError(
            "job_conflict",
            "Another sync or rebuild job is already running.",
            status_code=409,
        )
    try:
        try:
            report = run_rebuild(config, dry_run=dry_run, force=force, as_of=as_of)
        except CoordinationBusy as exc:
            raise ApiError(
                "job_conflict",
                "Another sync, rebuild, or database upgrade owns the maintenance lock.",
                status_code=409,
            ) from exc
        except HistoricalRebuildRejected as exc:
            raise ApiError(
                "historical_rebuild_rejected",
                str(exc),
                status_code=409,
            ) from exc
        except AnalysisSourceChanged as exc:
            raise ApiError(
                "analysis_source_changed",
                str(exc),
                status_code=409,
                details={"retryable": True},
            ) from exc
        requested = as_of or date.today()
        freshness = get_analysis_freshness(
            config,
            to_date=requested,
            include_daily=True,
            include_activity=True,
        )
        if not dry_run and freshness["status"] != "current":
            raise ApiError(
                "analysis_rebuild_incomplete",
                "The rebuild finished but freshness is not current.",
                status_code=409,
                details={"freshness": freshness},
            )
        return ensure_json_safe({**report.__dict__, "freshness": freshness})
    finally:
        job_coordinator.finish()


def submit_durable_sync_job(
    config: Config,
    payload: SyncJobSubmitRequest,
    *,
    submitted_by: str = "api",
) -> dict[str, Any]:
    """Persist a job before returning control to an API or CLI caller."""

    _require_schema(config)
    through = payload.through or date.today()
    since: date | None
    if payload.operation == "daily":
        from opentrainer.sync.daily import (
            default_daily_sync_since,
            durable_daily_job_items,
        )

        since = payload.from_date or default_daily_sync_since(
            config.db_path,
            backfill_since=config.backfill_since,
            overlap_days=config.daily_overlap_days,
            today=through,
        )
        items = durable_daily_job_items(since, through)
    elif payload.operation == "zones":
        since = payload.from_date
        item_key = (
            f"{since.isoformat()}/latest"
            if since is not None
            else f"batch:{payload.limit}"
        )
        items = [(payload.operation, item_key)]
    else:
        since = None
        item_key = f"batch:{payload.limit}"
        items = [(payload.operation, item_key)]
    return ensure_json_safe(
        submit_job(
            config.db_path,
            operation=payload.operation,
            items=items,
            submitted_by=submitted_by,
            parameters={
                "limit": payload.limit,
                "sleep_seconds": payload.sleep_seconds,
                "from_date": since.isoformat() if since else None,
                "through": through.isoformat() if payload.operation == "daily" else None,
            },
            requested_from=since,
            requested_through=through if payload.operation == "daily" else None,
        )
    )


def durable_job_detail(config: Config, job_id: int) -> dict[str, Any]:
    _require_schema(config)
    job = get_job(config.db_path, job_id)
    if job is None:
        raise ApiError("sync_job_not_found", "Sync job not found.", status_code=404)
    return ensure_json_safe(job)


def durable_job_list(
    config: Config,
    *,
    limit: int,
    status: str | None,
) -> dict[str, Any]:
    _require_schema(config)
    return ensure_json_safe(
        {"items": list_jobs(config.db_path, limit=limit, status=status)}
    )


def cancel_durable_sync_job(config: Config, job_id: int) -> dict[str, Any]:
    _require_schema(config)
    try:
        return ensure_json_safe(request_cancel(config.db_path, job_id))
    except KeyError as exc:
        raise ApiError(
            "sync_job_not_found", "Sync job not found.", status_code=404
        ) from exc


def resume_durable_sync_job(config: Config, job_id: int) -> dict[str, Any]:
    _require_schema(config)
    try:
        return ensure_json_safe(resume_job(config.db_path, job_id))
    except KeyError as exc:
        raise ApiError(
            "sync_job_not_found", "Sync job not found.", status_code=404
        ) from exc
    except ValueError as exc:
        raise ApiError(
            "sync_job_not_resumable",
            str(exc),
            status_code=409,
        ) from exc


def _daily_item_dates(
    domain: str,
    item_key: str,
    parameters: dict[str, Any],
) -> tuple[date, date]:
    """Resolve one persisted daily item boundary without widening its scope."""

    from opentrainer.sync.daily import DAILY_DATE_DOMAINS

    if domain in DAILY_DATE_DOMAINS:
        day = date.fromisoformat(item_key)
        return day, day
    if domain in {"activities", "lactate_threshold"}:
        parts = item_key.split("/", 1)
        if len(parts) != 2:
            raise ValueError(f"invalid {domain} item range: {item_key}")
        return date.fromisoformat(parts[0]), date.fromisoformat(parts[1])

    since_text = parameters.get("from_date")
    through_text = parameters.get("through")
    if not since_text or not through_text:
        raise ValueError(f"daily job has no persisted date range for {domain}")
    return date.fromisoformat(str(since_text)), date.fromisoformat(str(through_text))


def _analysis_has_data_blockers(db_path: Path, job_id: int) -> bool:
    with closing(sqlite3.connect(db_path)) as conn, conn:
        return (
            conn.execute(
                "SELECT 1 FROM sync_job_items "
                "WHERE job_id = ? AND domain <> 'analysis' "
                "AND status NOT IN ('success', 'skipped') LIMIT 1",
                (job_id,),
            ).fetchone()
            is not None
        )


def execute_durable_sync_job(
    config: Config,
    job_id: int,
    *,
    api_override: Any | None = None,
) -> dict[str, Any]:
    """Execute one durable job while retaining the legacy calculation core."""

    _require_schema(config)
    job = get_job(config.db_path, job_id)
    if job is None:
        raise ApiError("sync_job_not_found", "Sync job not found.", status_code=404)

    def failed_handler(
        _domain: str,
        _item_key: str,
        _parameters: dict[str, Any],
        *,
        code: str,
        message: str,
    ) -> dict[str, Any]:
        return {"status": "failed", "error_code": code, "error": message}

    if not job_coordinator.try_begin():
        return ensure_json_safe(
            run_job(
                config.db_path,
                job_id,
                lambda domain, item_key, parameters: failed_handler(
                    domain,
                    item_key,
                    parameters,
                    code="job_conflict",
                    message="Another sync or rebuild job is already running.",
                ),
            )
        )

    try:
        pending_domains = {
            str(item["domain"])
            for item in job.get("items", [])
            if item.get("status") == "pending"
        }
        needs_api = any(domain != "analysis" for domain in pending_domains)
        if api_override is not None:
            api, reason = api_override, None
        elif needs_api:
            api, reason = _sync.login_or_reason(config)
        else:
            api, reason = None, None

        def handler(
            domain: str,
            item_key: str,
            parameters: dict[str, Any],
        ) -> dict[str, Any]:
            if job["operation"] == "daily":
                if domain == "analysis":
                    if _analysis_has_data_blockers(config.db_path, job_id):
                        return failed_handler(
                            domain,
                            item_key,
                            parameters,
                            code="analysis_blocked",
                            message=(
                                "analysis rebuild blocked until every daily data "
                                "item succeeds"
                            ),
                        )
                    as_of = date.today()
                    try:
                        ensured = _sync.ensure_analysis_current(config, as_of=as_of)
                        raw_freshness = getattr(ensured, "freshness", None)
                        freshness = (
                            raw_freshness
                            if isinstance(raw_freshness, dict)
                            else None
                        )
                        if (
                            freshness is not None
                            and freshness.get("status") != "current"
                        ):
                            raise RuntimeError(
                                "analysis freshness verification did not return current"
                            )
                    except Exception as exc:
                        return failed_handler(
                            domain,
                            item_key,
                            parameters,
                            code="analysis_rebuild_failed",
                            message=f"analysis rebuild failed: {exc}",
                        )
                    return {
                        "status": "success",
                        "items": 0,
                        "freshness": freshness,
                        "cursor_after": as_of.isoformat(),
                        "coverage_start": parameters.get("from_date"),
                        "coverage_through": as_of.isoformat(),
                    }

                if api is None:
                    return failed_handler(
                        domain,
                        item_key,
                        parameters,
                        code="login_required",
                        message=reason or "Garmin login required.",
                    )
                if domain in _ACTIVITY_COMPONENT_DOMAINS:
                    try:
                        from opentrainer.analysis import constants as C
                        from opentrainer.sync.backfill_ftp import recompute_one
                        from opentrainer.sync.backfill_streams import (
                            fetch_and_store_activity_component,
                        )

                        garmin_activity_id = int(item_key)
                        with closing(sqlite3.connect(config.db_path)) as conn, conn:
                            conn.execute("PRAGMA foreign_keys = ON")
                            activity = conn.execute(
                                "SELECT id, sport, substr(start_time, 1, 10) "
                                "FROM activities "
                                "WHERE source = 'garmin' AND source_activity_id = ?",
                                (str(garmin_activity_id),),
                            ).fetchone()
                            if activity is None:
                                raise RuntimeError(
                                    f"activity {garmin_activity_id} is not projected"
                                )
                            component = _ACTIVITY_COMPONENT_DOMAINS[domain]
                            component_result = fetch_and_store_activity_component(
                                conn,
                                api,
                                int(activity[0]),
                                garmin_activity_id,
                                component,
                                raw_dir=config.raw_dir,
                            )
                            if (
                                component == "records"
                                and str(activity[1]) in C.CYCLE_SPORTS
                            ):
                                recompute_one(conn, int(activity[0]))
                            activity_day = str(activity[2])
                    except Exception as exc:
                        return failed_handler(
                            domain,
                            item_key,
                            parameters,
                            code="activity_component_failed",
                            message=str(exc),
                        )
                    return {
                        "status": "success",
                        "items": int(component_result),
                        "cursor_key": item_key,
                        "cursor_after": activity_day,
                        "coverage_start": activity_day,
                        "coverage_through": activity_day,
                    }
                try:
                    from opentrainer.sync.daily import (
                        get_latest_api_sync_run,
                        run_daily_sync,
                    )

                    item_since, item_through = _daily_item_dates(
                        domain,
                        item_key,
                        parameters,
                    )
                    daily_result = run_daily_sync(
                        db_path=config.db_path,
                        raw_dir=config.raw_dir,
                        api=api,
                        since=item_since,
                        through=item_through,
                        domains={domain},
                        include_activity_components=domain != "activities",
                    )
                    if domain == "activities":
                        activity_ids = tuple(
                            int(value)
                            for value in getattr(daily_result, "activity_ids", ())
                        )
                        append_job_items(
                            config.db_path,
                            job_id,
                            [
                                (component_domain, str(activity_id))
                                for activity_id in activity_ids
                                for component_domain in _ACTIVITY_COMPONENT_DOMAINS
                            ],
                            before_domain="analysis",
                        )
                    latest = get_latest_api_sync_run(config.db_path)
                except Exception as exc:
                    return failed_handler(
                        domain,
                        item_key,
                        parameters,
                        code="sync_item_failed",
                        message=str(exc),
                    )

                status = str(
                    getattr(
                        daily_result,
                        "status",
                        latest["status"] if latest is not None else "success",
                    )
                )
                error = getattr(
                    daily_result,
                    "error",
                    latest.get("error") if latest is not None else None,
                )
                errors = (
                    [
                        note
                        for note in latest.get("notes", [])
                        if note.get("type") == "error"
                    ]
                    if latest is not None
                    else []
                )
                if status not in {"success", "partial"}:
                    status = "failed"
                return {
                    "status": status,
                    "items": int(daily_result),
                    "error": error,
                    "errors": errors,
                    "cursor_after": (
                        item_through.isoformat() if status == "success" else None
                    ),
                    "coverage_start": item_since.isoformat(),
                    "coverage_through": item_through.isoformat(),
                }

            if api is None:
                return failed_handler(
                    domain,
                    item_key,
                    parameters,
                    code="login_required",
                    message=reason or "Garmin login required.",
                )
            try:
                since = (
                    date.fromisoformat(parameters["from_date"])
                    if parameters.get("from_date")
                    else None
                )
                through = (
                    date.fromisoformat(parameters["through"])
                    if parameters.get("through")
                    else None
                )
                action_result = _sync._run_action_locked(
                    api,
                    config,
                    domain,
                    limit=int(parameters.get("limit", 50)),
                    since=since,
                    through=through,
                    sleep_s=float(parameters.get("sleep_seconds", 0.5)),
                )
            except Exception as exc:
                return {"status": "failed", "error": str(exc)}
            status = (
                "success"
                if action_result.status == "success" and action_result.ok
                else action_result.status
            )
            if status not in {"success", "partial"}:
                status = "failed"
            return {
                "status": status,
                "items": action_result.items,
                "error": action_result.error,
                "errors": action_result.errors or [],
                "cursor_after": None,
                "coverage_start": parameters.get("from_date"),
                "coverage_through": parameters.get("through"),
            }

        try:
            with maintenance_lock(config.db_path):
                require_current_schema(config.db_path)
                return ensure_json_safe(run_job(config.db_path, job_id, handler))
        except CoordinationBusy:
            return ensure_json_safe(
                run_job(
                    config.db_path,
                    job_id,
                    lambda domain, item_key, parameters: failed_handler(
                        domain,
                        item_key,
                        parameters,
                        code="maintenance_busy",
                        message="The database maintenance lock is busy.",
                    ),
                )
            )
    finally:
        job_coordinator.finish()
