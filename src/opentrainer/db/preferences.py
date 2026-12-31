"""Validated JSON documents stored by the local preference tables.

The database keeps preference payloads as JSON so the schema can evolve without
adding a column for every UI option. These Pydantic models are the single
Python-side contract; API schemas can reuse or mirror them when the service is
introduced.
"""

from __future__ import annotations

import json
import warnings
from datetime import date
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PreferenceModel(BaseModel):
    """Base document with an explicit application schema version."""

    # Set True on models whose values feed the analysis rebuild, so saving
    # them invalidates derived snapshots (consumed by the settings repository).
    invalidates_analysis: ClassVar[bool] = False
    model_config = ConfigDict(
        extra="forbid", validate_assignment=True, populate_by_name=True
    )
    schema_version: Literal[1] = 1


class DisplayPreferences(PreferenceModel):
    theme: Literal["light", "dark", "system"] = "system"
    density: Literal["comfortable", "compact"] = "comfortable"
    units: Literal["metric", "imperial"] = "metric"
    # Which day a week starts on, for everything that groups training by week.
    # A display convention rather than an analysis parameter: it changes how
    # rows are bucketed at query time and never enters a stored snapshot, so it
    # does not invalidate the analysis. Training-plan scheduling keeps its own
    # Monday-based weeks (see `analysis/weeks.py`).
    week_start: Literal["monday", "sunday"] = "monday"
    # External OSM tiles are opt-in. A missing field in older preference JSON
    # must remain privacy-safe and parse as disabled.
    allow_osm_tiles: bool = False


class NavigationPreferences(PreferenceModel):
    favorites: list[str] = Field(default_factory=list, max_length=12)


class BackupPreferences(PreferenceModel):
    """Where paired backups go, when nothing overrides it.

    ``directory`` is stored as written rather than resolved, so a path under
    ``~`` keeps working if the home directory moves. It is validated at the API
    boundary, where the filesystem can be consulted; a stored value that has
    since become unusable must still load, or the settings page could not be
    opened to correct it.
    """

    directory: str | None = Field(default=None, max_length=4096)
    keep: int = Field(default=8, ge=1, le=60)


class AnalysisPreferences(PreferenceModel):
    invalidates_analysis: ClassVar[bool] = True
    vo2max_correction_factor: float = Field(default=1.0, ge=0.5, le=1.5)
    marathon_mileage_weeks: int = Field(default=26, ge=4, le=52)
    marathon_long_run_weeks: int = Field(default=10, ge=1, le=26)
    marathon_mileage_weight: float = Field(default=2 / 3, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def long_run_window_fits_mileage_window(self) -> AnalysisPreferences:
        if self.marathon_long_run_weeks > self.marathon_mileage_weeks:
            raise ValueError("marathon_long_run_weeks cannot exceed mileage window")
        return self


class DashboardPanel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)
    id: str = Field(min_length=1, max_length=80)
    visible: bool = True
    order: int = Field(default=0, ge=0)
    width: Literal[1, 2, 3] = 1


class DashboardLayout(PreferenceModel):
    panels: list[DashboardPanel] = Field(default_factory=list)


class ActivitySavedView(PreferenceModel):
    """Canonical activity-browser saved-view document.

    URL state is deliberately mapped into this document at the browser
    boundary.  ``page`` is not a saved setting: loading a view always starts
    at page one.
    """

    period: Literal["week", "month", "year", "custom"] = "week"
    anchor: date | None = None
    from_date: date | None = Field(default=None, alias="from")
    to_date: date | None = Field(default=None, alias="to")
    search: str = ""
    sports: list[str] = Field(default_factory=list)
    activity_types: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    equipment: list[str] = Field(default_factory=list)
    distance_min_m: float | None = Field(default=None, ge=0.0)
    distance_max_m: float | None = Field(default=None, ge=0.0)
    load_min: float | None = Field(default=None, ge=0.0)
    load_max: float | None = Field(default=None, ge=0.0)
    include_excluded: bool = False
    sort: Literal[
        "date_desc",
        "date_asc",
        "distance_desc",
        "distance_asc",
        "load_desc",
        "load_asc",
    ] = "date_desc"
    page_size: int = Field(default=50, ge=1, le=200)
    column_visibility: dict[str, bool] = Field(default_factory=dict)
    column_order: list[str] = Field(default_factory=list)
    density: Literal["comfortable", "compact"] = "comfortable"

    @model_validator(mode="after")
    def ranges_are_ordered(self) -> ActivitySavedView:
        for lower, upper, label in (
            (self.distance_min_m, self.distance_max_m, "distance"),
            (self.load_min, self.load_max, "load"),
        ):
            if lower is not None and upper is not None and lower > upper:
                raise ValueError(f"{label}_min cannot exceed {label}_max")
        if (
            self.from_date is not None
            and self.to_date is not None
            and self.from_date > self.to_date
        ):
            raise ValueError("from cannot be later than to")
        return self


def canonical_json(value: PreferenceModel | dict[str, Any]) -> str:
    """Serialize a preference document deterministically and JSON-safely."""

    payload = (
        value.model_dump(mode="json", exclude_none=True, by_alias=True)
        if isinstance(value, BaseModel)
        else value
    )
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def parse_preference_json[TPreference: PreferenceModel](
    value_json: str, model_type: type[TPreference]
) -> tuple[TPreference, list[str]]:
    """Parse a stored document, defaulting with a warning when it is unusable.

    Old/new application schema versions intentionally do not get best-effort
    field migration here. A later explicit migration can transform them; until
    then the caller receives defaults plus reasons and the app remains usable.
    """

    try:
        raw = json.loads(value_json)
    except (TypeError, json.JSONDecodeError):
        warnings.warn("Invalid preference JSON; using defaults", RuntimeWarning, stacklevel=2)
        return model_type(), ["invalid_json"]

    if not isinstance(raw, dict):
        warnings.warn("Invalid preference document; using defaults", RuntimeWarning, stacklevel=2)
        return model_type(), ["invalid_document"]

    if raw.get("schema_version", 1) != 1:
        warnings.warn(
            "Unsupported preference schema version; using defaults",
            RuntimeWarning,
            stacklevel=2,
        )
        return model_type(), ["unsupported_schema_version"]

    try:
        return model_type.model_validate(raw), []
    except ValueError:
        warnings.warn("Invalid preference fields; using defaults", RuntimeWarning, stacklevel=2)
        return model_type(), ["invalid_fields"]
