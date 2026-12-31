"""Compatibility facade for dashboard, performance, and recovery services.

Domain implementations live in :mod:`dashboard`, :mod:`performance`, and
:mod:`recovery`.  Routers and integrations can continue importing this module
without changing call signatures.  Dashboard dependencies are resolved at
call time so existing monkeypatch targets on this facade remain effective.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from opentrainer.api.services.dashboard import (
    _DASHBOARD_PANEL_TITLES,
    _dashboard_context,
    _maintenance_panel,
    build_dashboard,
    build_dashboard_panel,
)
from opentrainer.api.services.performance import (
    CURVE_METRICS,
    CURVE_WINDOWS_S,
    PROGNOSIS_TARGETS,
    _basis_distance,
    _basis_row,
    _best_stream_window,
    _interpolate_value,
    _local_today,
    _prediction_item,
    _prediction_quality,
    _sampling_gap_count,
    _sampling_gap_threshold,
    _shape_context,
    _snapshot_missing,
    performance_curves,
    performance_shape,
    prognosis,
)
from opentrainer.api.services.recovery import (
    _recovery_load_frame,
    _recovery_status_dict,
    recovery,
    recovery_history,
)
from opentrainer.config import Config

__all__ = [
    "CURVE_METRICS",
    "CURVE_WINDOWS_S",
    "PROGNOSIS_TARGETS",
    "_DASHBOARD_PANEL_TITLES",
    "_basis_distance",
    "_basis_row",
    "_best_stream_window",
    "_dashboard_context",
    "_interpolate_value",
    "_local_today",
    "_maintenance_panel",
    "_prediction_item",
    "_prediction_quality",
    "_recovery_load_frame",
    "_recovery_status_dict",
    "_sampling_gap_count",
    "_sampling_gap_threshold",
    "_shape_context",
    "_snapshot_missing",
    "dashboard",
    "dashboard_panel",
    "performance_curves",
    "performance_shape",
    "prognosis",
    "recovery",
    "recovery_history",
]


def dashboard(
    config: Config, from_date: date | None = None, to_date: date | None = None
) -> dict[str, Any]:
    """Return the legacy complete dashboard response."""
    return build_dashboard(
        config,
        from_date,
        to_date,
        performance_shape_service=performance_shape,
        prognosis_service=prognosis,
        recovery_service=recovery,
    )


def dashboard_panel(
    config: Config,
    panel_id: str,
    from_date: date | None = None,
    to_date: date | None = None,
) -> dict[str, Any]:
    """Return one independently evaluated dashboard panel."""
    return build_dashboard_panel(
        config,
        panel_id,
        from_date,
        to_date,
        performance_shape_service=performance_shape,
        prognosis_service=prognosis,
        recovery_service=recovery,
    )
