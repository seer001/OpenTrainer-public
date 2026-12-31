"""Typed health and runtime metadata contracts."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from opentrainer.api.schemas.settings import SyncRunResponse


class BuildProvenanceResponse(BaseModel):
    package_version: str
    git_sha: str | None = None
    build_id: str
    build_time_utc: str | None = None
    frontend_tree_hash: str | None = None
    schema_head: int | None = Field(default=None, ge=0)
    algorithm_versions: dict[str, str] = Field(default_factory=dict)
    toolchain: dict[str, str] = Field(default_factory=dict)
    source: Literal["manifest", "development"]


class DeploymentProvenanceResponse(BaseModel):
    artifact_type: Literal["wheel", "source"]
    build_id: str
    frontend_build: bool


class SystemStateResponse(BaseModel):
    schema_version: int = Field(ge=0)
    required_schema_version: int = Field(ge=0)
    migration_required: bool
    analysis_status: Literal[
        "current",
        "stale",
        "missing",
        "migration_required",
        "unavailable",
    ]
    analysis_reasons: list[str] = Field(default_factory=list)
    latest_snapshot_date: date | None = None
    requested_date: date
    current_local_date: date
    db_readable: bool


class CapabilityHealthResponse(BaseModel):
    state: Literal[
        "current",
        "stale",
        "missing",
        "partial",
        "failed",
        "not_provided",
        "unavailable",
    ]
    coverage: float | None = Field(default=None, ge=0, le=1)
    last_success: str | None = None
    reason: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(SystemStateResponse):
    status: Literal["ok", "degraded"]
    process: Literal["ok"]
    frontend_build: bool
    algorithm_version: str
    capabilities: dict[str, CapabilityHealthResponse]


class MetaResponse(SystemStateResponse):
    app_version: str
    timezone: str
    units: Literal["metric"]
    latest_sync: SyncRunResponse | None = None
    algorithm_versions: dict[str, str]
    build: BuildProvenanceResponse
    deployment: DeploymentProvenanceResponse
