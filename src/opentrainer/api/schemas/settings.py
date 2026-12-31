"""Preferences and saved-view API contracts."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from opentrainer.db.preferences import (
    ActivitySavedView,
    AnalysisPreferences,
    DashboardPanel,
    DisplayPreferences,
    NavigationPreferences,
)


class BackupSettingsPayload(BaseModel):
    """Where paired backups go. A null directory hands the choice back."""

    model_config = ConfigDict(extra="forbid")

    directory: str | None = Field(default=None, max_length=4096)
    keep: int = Field(default=8, ge=1, le=60)


class BackupSettingsResponse(BaseModel):
    """The stated destination, and the one that will actually be used.

    They differ whenever an environment variable or config.toml outranks the
    stored value, which the settings page has to be able to say out loud.
    """

    directory: str | None = None
    keep: int
    effective_directory: str
    effective_source: Literal["environment", "settings", "config_file", "default"]
    effective_directory_exists: bool


class AthleteProfilePayload(BaseModel):
    """The athlete's stated profile. Every field is optional.

    A PUT states the whole profile: omitting a field clears it, which is how the
    athlete hands the question back to config.toml or to derivation from their
    own data. Nothing here is required, because the analysis layer can work
    without any of it.
    """

    model_config = ConfigDict(extra="forbid")

    height_cm: float | None = Field(default=None, gt=0, le=300)
    birth_date: date | None = None
    gender: Literal["male", "female"] | None = None
    max_hr: int | None = Field(default=None, gt=0, le=250)
    resting_hr: int | None = Field(default=None, gt=0, le=250)
    hr_zones: list[int] | None = Field(default=None, min_length=4, max_length=5)
    hr_zones_cycling: list[int] | None = Field(default=None, min_length=4, max_length=5)

    @field_validator("hr_zones", "hr_zones_cycling")
    @classmethod
    def zones_must_ascend(cls, value: list[int] | None) -> list[int] | None:
        if value is not None and any(a >= b for a, b in zip(value, value[1:], strict=False)):
            raise ValueError("heart-rate zone bounds must ascend")
        return value


class AthleteProfileResponse(BaseModel):
    height_cm: float | None = None
    birth_date: str | None = None
    gender: str | None = None
    max_hr: int | None = None
    resting_hr: int | None = None
    hr_zones: list[int] | None = None
    hr_zones_cycling: list[int] | None = None
    updated_at: str | None = None
    warnings: list[str] = Field(default_factory=list)
    # What the analysis layer will actually use once config.toml fallbacks and
    # data-derived values are folded in, so the UI can show the difference
    # between "you stated this" and "this was worked out from your data".
    effective: dict[str, object]


class PreferenceResponse(BaseModel):
    key: str
    value: dict[str, Any]
    reasons: list[str] = Field(default_factory=list)


class DisplayPreferenceResponse(BaseModel):
    key: Literal["display"]
    value: DisplayPreferences
    reasons: list[str] = Field(default_factory=list)


class AnalysisPreferenceResponse(BaseModel):
    key: Literal["analysis"]
    value: AnalysisPreferences
    reasons: list[str] = Field(default_factory=list)


class NavigationPreferenceResponse(BaseModel):
    key: Literal["navigation"]
    value: NavigationPreferences
    reasons: list[str] = Field(default_factory=list)


class SavedViewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    view_type: Literal["activities", "report"]
    name: str = Field(min_length=1, max_length=120)
    config: ActivitySavedView | dict[str, Any]
    is_default: bool = False


class SavedViewPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: ActivitySavedView | dict[str, Any] | None = None
    is_default: bool | None = None

    @model_validator(mode="after")
    def patch_is_non_empty_and_non_nullable(self) -> SavedViewPatch:
        if not self.model_fields_set:
            raise ValueError("at least one saved view field is required")
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class SavedViewRename(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)


class SavedViewUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: ActivitySavedView | dict[str, Any]


class SavedViewDuplicate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    is_default: bool = False


class SavedViewResponse(BaseModel):
    id: int
    view_type: str
    name: str
    config: ActivitySavedView | dict[str, Any]
    schema_version: int
    is_default: bool
    created_at: str
    updated_at: str


class SavedViewsResponse(BaseModel):
    items: list[SavedViewResponse]


class SavedViewDeleteResponse(BaseModel):
    deleted: bool
    id: int


class DashboardLayoutResponse(BaseModel):
    schema_version: Literal[1] = 1
    panels: list[DashboardPanel]


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=50, ge=1, le=500)


class SyncRunResponse(BaseModel):
    started_at: str
    ended_at: str | None = None
    mode: str
    status: str
    items_synced: int
    error: str | None = None


class CoveragePointResponse(BaseModel):
    latest_date: str | None = None
    age_days: int | None = None


class SyncCoverageResponse(BaseModel):
    activity: CoveragePointResponse
    wellness: CoveragePointResponse
    hrv: CoveragePointResponse
    snapshot: CoveragePointResponse


class SyncErrorResponse(BaseModel):
    """Bounded diagnostic emitted by the compatibility sync workflow."""

    model_config = ConfigDict(extra="forbid")

    type: str
    error: str
    endpoint: str | None = Field(default=None, exclude_if=lambda value: value is None)
    activity_id: int | None = Field(default=None, exclude_if=lambda value: value is None)
    date: str | None = Field(default=None, exclude_if=lambda value: value is None)


class SyncStatusResponse(BaseModel):
    last: SyncRunResponse | None = None
    n_activities: int
    latest_activity: str | None = None
    coverage: SyncCoverageResponse
    partial_errors: list[SyncErrorResponse] = Field(default_factory=list)
    job_active: bool


class SyncActionResponse(BaseModel):
    status: str
    ok: bool
    items: int = Field(ge=0)
    error: str | None = None
    errors: list[SyncErrorResponse] = Field(default_factory=list)
    summary: str | None = None


class RebuildFreshnessResponse(BaseModel):
    status: str
    reasons: list[str] = Field(default_factory=list)
    latest_snapshot_date: str | None = None
    requested_date: str | None = None
    source_revision: int | None = None
    built_revision: int | None = None
    last_built_as_of: str | None = None


class AnalysisRebuildResponse(BaseModel):
    schema_version: int
    algorithm_version: str
    dry_run: bool
    skipped: bool
    activity_count: int
    daily_count: int
    method_counts: dict[str, int] = Field(default_factory=dict)
    changed_activity_count: int
    new_activity_count: int
    removed_activity_count: int
    changed_daily_count: int
    new_daily_count: int
    removed_daily_count: int
    duration_s: float
    warnings: list[str] = Field(default_factory=list)
    from_date: date | None = None
    freshness: RebuildFreshnessResponse
