"""Typed durable sync-job API contracts."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SyncOperation = Literal["daily", "streams", "zones", "lt", "rr"]
SyncJobStatus = Literal[
    "queued",
    "running",
    "success",
    "partial",
    "failed",
    "cancelled",
]
SyncJobItemStatus = Literal[
    "pending",
    "running",
    "success",
    "failed",
    "skipped",
    "cancelled",
]


class SyncJobSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: SyncOperation
    limit: int = Field(default=50, ge=1, le=500)
    sleep_seconds: float = Field(default=0.5, ge=0, le=60)
    from_date: date | None = None
    through: date | None = None

    @model_validator(mode="after")
    def validate_range(self) -> SyncJobSubmitRequest:
        if self.from_date and self.through and self.from_date > self.through:
            raise ValueError("from_date must not be after through")
        if self.operation not in {"daily", "zones"} and self.from_date is not None:
            raise ValueError("from_date is supported only for daily and zones jobs")
        if self.operation != "daily" and self.through is not None:
            raise ValueError("through is supported only for daily jobs")
        return self


class SyncJobParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(ge=1, le=500)
    sleep_seconds: float = Field(ge=0, le=60)
    from_date: str | None = None
    through: str | None = None


class SyncItemError(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str | None = None
    domain: str | None = None
    date: str | None = None
    activity_id: int | None = None
    error: str | None = None
    code: str | None = None
    message: str | None = None


class SyncItemFreshness(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str
    reasons: list[str] = Field(default_factory=list)
    latest_snapshot_date: str | None = None
    requested_date: str | None = None
    source_revision: int | None = None
    built_revision: int | None = None
    algorithm_version: str | None = None


class SyncJobItemResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["success", "partial", "failed", "skipped", "cancelled"]
    items: int | None = None
    error_code: str | None = None
    error: str | None = None
    errors: list[SyncItemError] = Field(default_factory=list)
    freshness: SyncItemFreshness | None = None
    cursor_key: str | None = None
    cursor_after: str | None = None
    coverage_start: str | None = None
    coverage_through: str | None = None


class SyncJobItemResponse(BaseModel):
    id: int
    job_id: int
    ordinal: int
    domain: str
    item_key: str
    status: SyncJobItemStatus
    attempts: int
    available_at: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    cursor_before: str | None = None
    cursor_after: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    result: SyncJobItemResult | None = None


class SyncJobResponse(BaseModel):
    id: int
    job_key: str
    operation: str
    submitted_by: str
    status: SyncJobStatus
    submitted_at: str
    started_at: str | None = None
    ended_at: str | None = None
    cancel_requested_at: str | None = None
    requested_from: str | None = None
    requested_through: str | None = None
    parameters: SyncJobParameters
    total_items: int
    completed_items: int
    failed_items: int
    error_code: str | None = None
    error_message: str | None = None
    legacy_sync_run_id: int | None = None
    items: list[SyncJobItemResponse] = Field(default_factory=list)


class SyncJobSummaryResponse(BaseModel):
    id: int
    job_key: str
    operation: str
    submitted_by: str
    status: SyncJobStatus
    submitted_at: str
    started_at: str | None = None
    ended_at: str | None = None
    cancel_requested_at: str | None = None
    requested_from: str | None = None
    requested_through: str | None = None
    parameters: SyncJobParameters
    total_items: int
    completed_items: int
    failed_items: int
    error_code: str | None = None
    error_message: str | None = None
    legacy_sync_run_id: int | None = None


class SyncJobListResponse(BaseModel):
    items: list[SyncJobSummaryResponse]
