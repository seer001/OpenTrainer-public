"""Health and metadata endpoints."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, Request, Response

from opentrainer.analysis import constants as C
from opentrainer.api.deps import get_config
from opentrainer.api.errors import ensure_json_safe
from opentrainer.api.schemas.system import HealthResponse, MetaResponse
from opentrainer.build import load_build_manifest, package_version
from opentrainer.config import Config
from opentrainer.db import analysis_snapshots as snapshot_repo
from opentrainer.db.migrate import (
    current_version,
    readonly_connection,
    required_schema_version,
)

router = APIRouter(prefix="/api/v1", tags=["system"])


def _app_version() -> str:
    return package_version()


def _frontend_build_exists(request: Request) -> bool:
    web_root = getattr(
        request.app.state,
        "web_root",
        Path(__file__).resolve().parents[2] / "web_dist",
    )
    return (Path(web_root) / "index.html").is_file()


def _latest_sync(config: Config) -> dict[str, Any] | None:
    try:
        with readonly_connection(config.db_path) as conn:
            row = conn.execute(
                "SELECT started_at, ended_at, mode, status, items_synced, error "
                "FROM sync_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()
    except (OSError, RuntimeError, sqlite3.Error):
        return None
    if row is None:
        return None
    return dict(
        zip(
            ("started_at", "ended_at", "mode", "status", "items_synced", "error"),
            row,
            strict=True,
        )
    )


def _database_state(config: Config) -> tuple[bool, int]:
    try:
        with config.db_path.open("rb") as handle:
            if handle.read(16) != b"SQLite format 3\x00":
                return False, 0
    except (OSError, RuntimeError):
        return False, 0
    try:
        with readonly_connection(config.db_path) as conn:
            conn.execute("SELECT 1").fetchone()
        return True, _safe_current_version(config)
    except (OSError, RuntimeError, sqlite3.Error):
        return False, _safe_current_version(config)


def _safe_current_version(config: Config) -> int:
    """Read schema metadata without turning a corrupt SQLite file into a 500."""
    try:
        return current_version(config.db_path)
    except (OSError, RuntimeError, sqlite3.Error):
        return 0


def _analysis_state(
    config: Config,
    *,
    readable: bool,
    schema_version: int,
    requested_date: date,
) -> tuple[str, list[str], str | None]:
    required = required_schema_version()
    if not readable:
        return "unavailable", ["database_unreadable"], None
    if schema_version < required:
        return "migration_required", ["schema_upgrade_required"], None
    if schema_version > required:
        return "unavailable", ["application_upgrade_required"], None
    try:
        with readonly_connection(config.db_path) as conn:
            freshness = snapshot_repo.snapshot_freshness(
                conn,
                algorithm_version=C.CURRENT_ALGORITHM_VERSION,
                to_date=requested_date,
                include_daily=True,
            )
            latest_row = conn.execute("SELECT MAX(date) FROM daily_analysis").fetchone()
    except (OSError, RuntimeError, sqlite3.Error):
        return "unavailable", ["analysis_state_unreadable"], None
    latest = (
        str(latest_row[0])
        if latest_row is not None and latest_row[0] is not None
        else None
    )
    reasons = list(freshness["reasons"])
    status = "missing" if "daily_snapshot_missing" in reasons else str(freshness["status"])
    return status, reasons, latest


def _system_state(config: Config) -> dict[str, Any]:
    readable, schema_version = _database_state(config)
    required = required_schema_version()
    current_local_date = datetime.now().astimezone().date()
    analysis_status, analysis_reasons, latest_snapshot_date = _analysis_state(
        config,
        readable=readable,
        schema_version=schema_version,
        requested_date=current_local_date,
    )
    migration_required = schema_version < required
    return {
        "schema_version": schema_version,
        "required_schema_version": required,
        "migration_required": migration_required,
        "analysis_status": analysis_status,
        "analysis_reasons": analysis_reasons,
        "latest_snapshot_date": latest_snapshot_date,
        "requested_date": current_local_date,
        "current_local_date": current_local_date,
        "db_readable": readable,
    }


def _coverage_capability(
    conn: sqlite3.Connection,
    domain: str,
    *,
    total_activities: int,
) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT state, COUNT(*), MAX(last_success_at) "
        "FROM activity_data_coverage WHERE domain = ? GROUP BY state",
        (domain,),
    ).fetchall()
    counts = {str(row[0]): int(row[1]) for row in rows}
    covered = sum(
        counts.get(state, 0) for state in ("present", "complete", "not_provided")
    )
    last_successes = [str(row[2]) for row in rows if row[2] is not None]
    if total_activities == 0:
        state = "missing"
        reason = "activities_missing"
        coverage = None
    elif not rows:
        state = "missing"
        reason = f"{domain}_coverage_missing"
        coverage = 0.0
    elif counts.get("failed", 0):
        state = "partial"
        reason = f"{domain}_items_failed"
        coverage = covered / total_activities
    elif counts.get("pending", 0) or counts.get("partial", 0) or covered < total_activities:
        state = "partial"
        reason = f"{domain}_coverage_incomplete"
        coverage = covered / total_activities
    else:
        state = "current"
        reason = None
        coverage = 1.0
    return {
        "state": state,
        "coverage": coverage,
        "last_success": max(last_successes) if last_successes else None,
        "reason": reason,
        "details": {"states": counts, "total_activities": total_activities},
    }


def _latest_backup_capability(config: Config) -> dict[str, Any]:
    from opentrainer.db.restore import (
        configured_backup_directories,
        latest_complete_backup_manifest,
    )

    directories = configured_backup_directories(config)
    latest = latest_complete_backup_manifest(directories)
    if latest is None:
        return {
            "state": "missing",
            "coverage": None,
            "last_success": None,
            "reason": "complete_backup_pair_missing",
            "details": {
                "searched_directories": [str(path) for path in directories],
            },
        }
    created_at: str | None = None
    try:
        payload = json.loads(latest.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("created_at"), str):
            created_at = payload["created_at"]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    if created_at is None:
        created_at = datetime.fromtimestamp(latest.stat().st_mtime, tz=UTC).isoformat()
    try:
        parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        age_days = (
            datetime.now(UTC) - parsed.astimezone(UTC)
        ).total_seconds() / 86400
    except ValueError:
        age_days = None
    fresh = age_days is not None and age_days <= 9
    return {
        "state": "current" if fresh else "stale",
        "coverage": 1.0,
        "last_success": created_at,
        "reason": None if fresh else "backup_older_than_9_days",
        "details": {
            "manifest": latest.name,
            "directory": str(latest.parent),
            "age_days": age_days,
        },
    }


def _capability_health(config: Config, state: dict[str, Any]) -> dict[str, Any]:
    unavailable: dict[str, Any] = {
        "state": "unavailable",
        "coverage": None,
        "last_success": None,
        "reason": "database_unreadable",
        "details": {},
    }
    capabilities: dict[str, dict[str, Any]] = {
        name: dict(unavailable)
        for name in ("archive", "sync", "analysis", "sleep", "laps", "zones", "hrv", "rr")
    }
    capabilities["backup"] = _latest_backup_capability(config)
    required = required_schema_version()
    if not state["db_readable"] or state["schema_version"] != required:
        reason = (
            (
                "schema_upgrade_required"
                if state["schema_version"] < required
                else "application_upgrade_required"
            )
            if state["db_readable"]
            else "database_unreadable"
        )
        for name, capability in capabilities.items():
            if name != "backup":
                capability["reason"] = reason
        return capabilities

    try:
        with readonly_connection(config.db_path) as conn:
            total_activities = int(
                conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0]
            )
            archive = conn.execute(
                "SELECT COUNT(*), "
                "SUM(CASE WHEN parse_status = 'parsed' THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN parse_status = 'failed' THEN 1 ELSE 0 END), "
                "MAX(CASE WHEN parse_status = 'parsed' THEN parsed_at END) "
                "FROM archive_captures"
            ).fetchone()
            archive_total = int(archive[0] or 0)
            archive_parsed = int(archive[1] or 0)
            archive_failed = int(archive[2] or 0)
            capabilities["archive"] = {
                "state": (
                    "missing"
                    if archive_total == 0
                    else (
                        "partial"
                        if archive_failed or archive_parsed < archive_total
                        else "current"
                    )
                ),
                "coverage": (
                    archive_parsed / archive_total if archive_total else 0.0
                ),
                "last_success": str(archive[3]) if archive[3] is not None else None,
                "reason": (
                    "archive_capture_missing"
                    if archive_total == 0
                    else (
                        "archive_parse_incomplete"
                        if archive_failed or archive_parsed < archive_total
                        else None
                    )
                ),
                "details": {
                    "captures": archive_total,
                    "parsed": archive_parsed,
                    "failed": archive_failed,
                },
            }

            sync = conn.execute(
                "SELECT ended_at, status FROM sync_runs "
                "WHERE status IN ('success', 'partial') ORDER BY id DESC LIMIT 1"
            ).fetchone()
            capabilities["sync"] = {
                "state": (
                    "missing"
                    if sync is None
                    else ("partial" if sync[1] == "partial" else "current")
                ),
                "coverage": None,
                "last_success": str(sync[0]) if sync and sync[0] else None,
                "reason": (
                    "successful_sync_missing"
                    if sync is None
                    else ("latest_sync_partial" if sync[1] == "partial" else None)
                ),
                "details": {"latest_status": str(sync[1]) if sync else None},
            }

            capabilities["analysis"] = {
                "state": (
                    "current"
                    if state["analysis_status"] == "current"
                    else (
                        "missing"
                        if state["analysis_status"] == "missing"
                        else "stale"
                    )
                ),
                "coverage": None,
                "last_success": state["latest_snapshot_date"],
                "reason": (
                    None
                    if state["analysis_status"] == "current"
                    else ",".join(state["analysis_reasons"])
                ),
                "details": {"algorithm_version": C.CURRENT_ALGORITHM_VERSION},
            }

            wellness_total = int(
                conn.execute("SELECT COUNT(*) FROM daily_wellness").fetchone()[0]
            )
            sleep = conn.execute(
                "SELECT COUNT(*), MAX(date) FROM daily_wellness WHERE "
                "sleep_duration_s IS NOT NULL OR sleep_deep_s IS NOT NULL OR "
                "sleep_light_s IS NOT NULL OR sleep_rem_s IS NOT NULL OR "
                "sleep_awake_s IS NOT NULL OR sleep_score IS NOT NULL"
            ).fetchone()
            sleep_count = int(sleep[0] or 0)
            capabilities["sleep"] = {
                "state": "current" if sleep_count else "missing",
                "coverage": (
                    sleep_count / wellness_total if wellness_total else None
                ),
                "last_success": str(sleep[1]) if sleep[1] is not None else None,
                "reason": None if sleep_count else "sleep_not_recorded",
                "details": {
                    "days_with_data": sleep_count,
                    "wellness_days": wellness_total,
                },
            }

            capabilities["laps"] = _coverage_capability(
                conn, "laps", total_activities=total_activities
            )
            capabilities["zones"] = _coverage_capability(
                conn, "zones", total_activities=total_activities
            )

            hrv = conn.execute(
                "SELECT COUNT(*), MAX(date) FROM hrv_nightly"
            ).fetchone()
            hrv_count = int(hrv[0] or 0)
            capabilities["hrv"] = {
                "state": "current" if hrv_count else "missing",
                "coverage": hrv_count / wellness_total if wellness_total else None,
                "last_success": str(hrv[1]) if hrv[1] is not None else None,
                "reason": None if hrv_count else "hrv_not_recorded",
                "details": {"days_with_data": hrv_count},
            }

            rr = conn.execute(
                "SELECT COUNT(*), MAX(a.start_time) FROM activity_rr r "
                "JOIN activities a ON a.id = r.activity_id"
            ).fetchone()
            rr_count = int(rr[0] or 0)
            capabilities["rr"] = {
                "state": "current" if rr_count else "not_provided",
                "coverage": None,
                "last_success": str(rr[1]) if rr[1] is not None else None,
                "reason": None if rr_count else "device_not_provided",
                "details": {"intervals": rr_count},
            }
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        reason = f"capability_query_failed:{type(exc).__name__}"
        for name, capability in capabilities.items():
            if name != "backup":
                capability.update(
                    {
                        "state": "unavailable",
                        "coverage": None,
                        "last_success": None,
                        "reason": reason,
                        "details": {},
                    }
                )
    return capabilities


@router.post("/backup/export", include_in_schema=True)
def backup_export_endpoint(request: Request) -> Response:
    """Produce one downloadable file containing a complete backup set.

    POST rather than GET: this writes a new backup (into a temporary
    directory) and holds the maintenance lock while doing so, so it must not
    be reachable by a link prefetch or a browser retry.
    """

    from opentrainer.api.services.backup import export_backup_archive

    name, payload = export_backup_archive(get_config(request))
    return Response(
        content=payload,
        media_type="application/gzip",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Content-Length": str(len(payload)),
        },
    )


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> dict[str, Any]:
    cfg = get_config(request)
    state = _system_state(cfg)
    body = {
        "status": (
            "ok"
            if state["db_readable"]
            and not state["migration_required"]
            and state["analysis_status"] == "current"
            else "degraded"
        ),
        "process": "ok",
        "frontend_build": _frontend_build_exists(request),
        "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
        "capabilities": _capability_health(cfg, state),
        **state,
    }
    return cast(dict[str, Any], ensure_json_safe(body))


@router.get("/meta", response_model=MetaResponse)
def meta(request: Request) -> dict[str, Any]:
    cfg = get_config(request)
    state = _system_state(cfg)
    build = load_build_manifest()
    frontend_build = _frontend_build_exists(request)
    body = {
        "app_version": _app_version(),
        "timezone": str(datetime.now().astimezone().tzinfo),
        "units": "metric",
        "latest_sync": _latest_sync(cfg),
        "algorithm_versions": C.ALGORITHM_VERSIONS,
        "build": build,
        "deployment": {
            "artifact_type": "wheel" if build["source"] == "manifest" else "source",
            "build_id": build["build_id"],
            "frontend_build": frontend_build,
        },
        **state,
    }
    return cast(dict[str, Any], ensure_json_safe(body))
