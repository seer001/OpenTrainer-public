"""Dashboard aggregation isolated from performance and recovery domains."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from opentrainer.analysis import db
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.analysis import (
    activity_dashboard_summary,
    get_analysis_freshness,
    plan_dashboard_summary,
)
from opentrainer.config import Config
from opentrainer.db.migrate import current_version, required_schema_version

PerformanceShapeService = Callable[[Config, int, date | None], dict[str, Any]]
PrognosisService = Callable[[Config, date | None], dict[str, Any]]
RecoveryService = Callable[[Config, date], dict[str, Any]]


def _local_today() -> date:
    return datetime.now().astimezone().date()


def _maintenance_panel(reason: str) -> dict[str, Any]:
    return {"status": "maintenance", "data": None, "reason": reason}


def _dashboard_context(
    config: Config,
    from_date: date | None,
    to_date: date | None,
) -> tuple[date, date, int, int, bool, dict[str, Any]]:
    resolved_to = to_date or _local_today()
    resolved_from = from_date or (resolved_to - timedelta(days=29))
    if resolved_from > resolved_to:
        raise ApiError(
            "invalid_date_range",
            "The from date must not be later than the to date.",
            status_code=400,
        )
    schema_version = current_version(config.db_path)
    required_version = required_schema_version()
    migration_required = schema_version < required_version
    if migration_required:
        freshness: dict[str, Any] = {
            "status": "migration_required",
            "reasons": ["schema_upgrade_required"],
            "latest_snapshot_date": None,
            "requested_date": resolved_to.isoformat(),
            "source_revision": None,
            "built_revision": None,
            "last_built_as_of": None,
        }
    else:
        freshness = get_analysis_freshness(
            config,
            from_date=resolved_from,
            to_date=resolved_to,
            include_daily=True,
            include_activity=True,
        )
        if "daily_snapshot_missing" in freshness["reasons"]:
            freshness["status"] = "missing"
    return (
        resolved_from,
        resolved_to,
        schema_version,
        required_version,
        migration_required,
        freshness,
    )


def build_dashboard(
    config: Config,
    from_date: date | None,
    to_date: date | None,
    *,
    performance_shape_service: PerformanceShapeService,
    prognosis_service: PrognosisService,
    recovery_service: RecoveryService,
) -> dict[str, Any]:
    (
        resolved_from,
        resolved_to,
        schema_version,
        required_version,
        migration_required,
        freshness,
    ) = _dashboard_context(config, from_date, to_date)
    if migration_required:

        def _maintenance(panel_id: str, title: str) -> dict[str, Any]:
            return {
                "id": panel_id,
                "title": title,
                "configurable": True,
                **_maintenance_panel("schema_migration_required"),
            }

        return ensure_json_safe(
            {
                "from": resolved_from,
                "to": resolved_to,
                "analysis": {
                    **freshness,
                    "schema_version": schema_version,
                    "required_schema_version": required_version,
                    "migration_required": True,
                },
                "panels": [
                    _maintenance("activity_browser", "活動總覽"),
                    _maintenance("load", "訓練負荷"),
                    _maintenance("performance", "表現趨勢"),
                    _maintenance("recovery", "恢復狀態"),
                    _maintenance("prognosis", "成績預測"),
                    _maintenance("training_plan", "訓練計畫"),
                    _maintenance("sync", "同步與資料新鮮度"),
                ],
            }
        )
    summary = activity_dashboard_summary(config, resolved_from, resolved_to)
    plan = plan_dashboard_summary(config, resolved_from, resolved_to)
    shape_panel: dict[str, Any]
    if freshness["status"] != "current":
        maintenance_reason = (
            "schema_migration_required"
            if migration_required
            else (
                "analysis_snapshot_missing"
                if freshness["status"] == "missing"
                else "analysis_rebuild_required"
            )
        )
        shape_panel = _maintenance_panel(maintenance_reason)
        recovery_panel = _maintenance_panel(maintenance_reason)
    else:
        try:
            shape = performance_shape_service(
                config,
                (resolved_to - resolved_from).days + 1,
                resolved_to,
            )
            shape_panel = {"status": "ok", "data": shape}
        except ApiError as exc:
            shape_panel = _maintenance_panel(exc.details.get("maintenance", exc.code))
        try:
            recovery_data = recovery_service(config, resolved_to)
            recovery_panel = {"status": "ok", "data": recovery_data}
        except ApiError as exc:
            recovery_panel = _maintenance_panel(
                exc.details.get("maintenance", exc.code)
            )
    if freshness["status"] != "current":
        prognosis_panel = _maintenance_panel(maintenance_reason)
    else:
        try:
            prognosis_panel = {
                "status": "ok",
                "data": prognosis_service(config, resolved_to),
            }
        except ApiError as exc:
            prognosis_panel = _maintenance_panel(
                exc.details.get("maintenance", exc.code)
            )
    sync_data = db.load_last_sync(config)
    panels = [
        {
            "id": "activity_browser",
            "title": "活動總覽",
            "configurable": True,
            "status": "ok",
            "data": summary,
        },
        {
            "id": "load",
            "title": "訓練負荷",
            "configurable": True,
            "status": shape_panel["status"],
            "data": (
                shape_panel["data"].get("latest", {})
                if isinstance(shape_panel["data"], dict)
                else None
            ),
        },
        {
            "id": "performance",
            "title": "表現趨勢",
            "configurable": True,
            "status": shape_panel["status"],
            "data": shape_panel["data"],
        },
        {"id": "recovery", "title": "恢復狀態", "configurable": True, **recovery_panel},
        {
            "id": "prognosis",
            "title": "成績預測",
            "configurable": True,
            **prognosis_panel,
        },
        {
            "id": "training_plan",
            "title": "訓練計畫",
            "configurable": True,
            "status": "ok",
            "data": plan,
        },
        {
            "id": "sync",
            "title": "同步與資料新鮮度",
            "configurable": True,
            "status": "ok",
            "data": sync_data,
        },
    ]
    analysis_state = {
        **freshness,
        "schema_version": schema_version,
        "required_schema_version": required_version,
        "migration_required": migration_required,
    }
    return ensure_json_safe(
        {
            "from": resolved_from,
            "to": resolved_to,
            "analysis": analysis_state,
            "panels": panels,
        }
    )


_DASHBOARD_PANEL_TITLES = {
    "activity_browser": "活動總覽",
    "load": "訓練負荷",
    "performance": "表現趨勢",
    "recovery": "恢復狀態",
    "prognosis": "成績預測",
    "training_plan": "訓練計畫",
    "sync": "同步與資料新鮮度",
}


def build_dashboard_panel(
    config: Config,
    panel_id: str,
    from_date: date | None,
    to_date: date | None,
    *,
    performance_shape_service: PerformanceShapeService,
    prognosis_service: PrognosisService,
    recovery_service: RecoveryService,
) -> dict[str, Any]:
    """Build one panel without evaluating unrelated dashboard domains."""
    (
        resolved_from,
        resolved_to,
        schema_version,
        required_version,
        migration_required,
        freshness,
    ) = _dashboard_context(config, from_date, to_date)
    title = _DASHBOARD_PANEL_TITLES[panel_id]
    base = {"id": panel_id, "title": title, "configurable": True}

    if migration_required:
        panel = {**base, **_maintenance_panel("schema_migration_required")}
    elif panel_id == "activity_browser":
        panel = {
            **base,
            "status": "ok",
            "data": activity_dashboard_summary(config, resolved_from, resolved_to),
        }
    elif panel_id == "training_plan":
        panel = {
            **base,
            "status": "ok",
            "data": plan_dashboard_summary(config, resolved_from, resolved_to),
        }
    elif panel_id == "sync":
        panel = {
            **base,
            "status": "ok",
            "data": db.load_last_sync(config),
        }
    elif freshness["status"] != "current":
        reason = (
            "analysis_snapshot_missing"
            if freshness["status"] == "missing"
            else "analysis_rebuild_required"
        )
        panel = {**base, **_maintenance_panel(reason)}
    elif panel_id in {"load", "performance"}:
        try:
            shape = performance_shape_service(
                config,
                (resolved_to - resolved_from).days + 1,
                resolved_to,
            )
            panel = {
                **base,
                "status": "ok",
                "data": shape.get("latest", {}) if panel_id == "load" else shape,
            }
        except ApiError as exc:
            panel = {
                **base,
                **_maintenance_panel(exc.details.get("maintenance", exc.code)),
            }
    elif panel_id == "recovery":
        try:
            panel = {
                **base,
                "status": "ok",
                "data": recovery_service(config, resolved_to),
            }
        except ApiError as exc:
            panel = {
                **base,
                **_maintenance_panel(exc.details.get("maintenance", exc.code)),
            }
    else:
        try:
            panel = {
                **base,
                "status": "ok",
                "data": prognosis_service(config, resolved_to),
            }
        except ApiError as exc:
            panel = {
                **base,
                **_maintenance_panel(exc.details.get("maintenance", exc.code)),
            }

    return ensure_json_safe(
        {
            "from": resolved_from,
            "to": resolved_to,
            "analysis": {
                **freshness,
                "schema_version": schema_version,
                "required_schema_version": required_version,
                "migration_required": migration_required,
            },
            "panel": panel,
        }
    )
