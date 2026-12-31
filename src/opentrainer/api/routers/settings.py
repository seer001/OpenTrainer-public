"""Preferences, dashboard layout, and saved-view routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from opentrainer.api.deps import get_config
from opentrainer.api.repositories.athlete import profile_resource, save_profile
from opentrainer.api.repositories.settings import (
    create_saved_view,
    delete_saved_view,
    duplicate_saved_view,
    get_layout,
    get_preference,
    get_saved_view,
    list_saved_views,
    patch_saved_view,
    put_layout,
    put_preference,
    rename_saved_view,
    set_default_saved_view,
    update_saved_view,
)
from opentrainer.api.schemas.settings import (
    AnalysisPreferenceResponse,
    AthleteProfilePayload,
    AthleteProfileResponse,
    BackupSettingsPayload,
    BackupSettingsResponse,
    DashboardLayoutResponse,
    DisplayPreferenceResponse,
    NavigationPreferenceResponse,
    PreferenceResponse,
    SavedViewCreate,
    SavedViewDeleteResponse,
    SavedViewDuplicate,
    SavedViewPatch,
    SavedViewRename,
    SavedViewResponse,
    SavedViewsResponse,
    SavedViewUpdate,
)
from opentrainer.db.preferences import (
    AnalysisPreferences,
    DisplayPreferences,
    NavigationPreferences,
)

router = APIRouter(prefix="/api/v1", tags=["settings"])


@router.get("/settings/athlete", response_model=AthleteProfileResponse)
def athlete_profile_endpoint(request: Request) -> dict[str, Any]:
    return profile_resource(get_config(request))


@router.put("/settings/athlete", response_model=AthleteProfileResponse)
def athlete_profile_write_endpoint(
    request: Request, payload: AthleteProfilePayload
) -> dict[str, Any]:
    config = get_config(request)
    legacy_fields = [
        field
        for field in ("hr_zones", "hr_zones_cycling")
        if (value := getattr(payload, field)) is not None and len(value) == 5
    ]
    save_profile(config, payload.model_dump())
    warnings = [f"legacy_terminal_cap_dropped:{field}" for field in legacy_fields]
    return profile_resource(config, warnings=warnings)


@router.get("/settings/backup", response_model=BackupSettingsResponse)
def backup_settings_endpoint(request: Request) -> dict[str, Any]:
    from opentrainer.api.services.backup import backup_settings_resource

    return backup_settings_resource(get_config(request))


@router.put("/settings/backup", response_model=BackupSettingsResponse)
def backup_settings_write_endpoint(
    request: Request, payload: BackupSettingsPayload
) -> dict[str, Any]:
    from opentrainer.api.services.backup import (
        backup_settings_resource,
        validate_backup_directory,
    )

    config = get_config(request)
    directory = (
        str(validate_backup_directory(config, payload.directory))
        if payload.directory is not None and payload.directory.strip()
        else None
    )
    put_preference(config, "backup", {"directory": directory, "keep": payload.keep})
    return backup_settings_resource(config)


@router.get("/preferences/display", response_model=DisplayPreferenceResponse)
def display_preference_get(request: Request) -> dict:
    return get_preference(get_config(request), "display")


@router.put("/preferences/display", response_model=DisplayPreferenceResponse)
def display_preference_put(request: Request, payload: DisplayPreferences) -> dict:
    return put_preference(
        get_config(request),
        "display",
        payload.model_dump(mode="json"),
    )


@router.get("/preferences/analysis", response_model=AnalysisPreferenceResponse)
def analysis_preference_get(request: Request) -> dict:
    return get_preference(get_config(request), "analysis")


@router.put("/preferences/analysis", response_model=AnalysisPreferenceResponse)
def analysis_preference_put(request: Request, payload: AnalysisPreferences) -> dict:
    return put_preference(
        get_config(request),
        "analysis",
        payload.model_dump(mode="json"),
    )


@router.get("/preferences/navigation", response_model=NavigationPreferenceResponse)
def navigation_preference_get(request: Request) -> dict:
    return get_preference(get_config(request), "navigation")


@router.put("/preferences/navigation", response_model=NavigationPreferenceResponse)
def navigation_preference_put(request: Request, payload: NavigationPreferences) -> dict:
    return put_preference(
        get_config(request),
        "navigation",
        payload.model_dump(mode="json"),
    )


@router.get("/preferences/{key}", response_model=PreferenceResponse, deprecated=True)
def preference_get(request: Request, key: str) -> dict:
    return get_preference(get_config(request), key)


@router.put("/preferences/{key}", response_model=PreferenceResponse, deprecated=True)
def preference_put(request: Request, key: str, payload: dict[str, Any]) -> dict:
    return put_preference(get_config(request), key, payload)


@router.get("/dashboard/layout", response_model=DashboardLayoutResponse)
def layout_get(request: Request) -> dict:
    return get_layout(get_config(request))


@router.put("/dashboard/layout", response_model=DashboardLayoutResponse)
def layout_put(request: Request, payload: dict[str, Any]) -> dict:
    return put_layout(get_config(request), payload)


@router.get("/saved-views", response_model=SavedViewsResponse)
def saved_views(request: Request) -> dict:
    return list_saved_views(get_config(request))


@router.get("/saved-views/{view_id}", response_model=SavedViewResponse)
def saved_view_detail(request: Request, view_id: int) -> dict:
    return get_saved_view(get_config(request), view_id)


@router.post("/saved-views", response_model=SavedViewResponse)
def saved_view_create(request: Request, payload: SavedViewCreate) -> dict:
    return create_saved_view(
        get_config(request),
        payload.model_dump(mode="json", by_alias=True),
    )


@router.patch("/saved-views/{view_id}", response_model=SavedViewResponse)
def saved_view_patch(request: Request, view_id: int, payload: SavedViewPatch) -> dict:
    return patch_saved_view(
        get_config(request),
        view_id,
        payload.model_dump(mode="json", by_alias=True, exclude_unset=True),
    )


@router.put("/saved-views/{view_id}", response_model=SavedViewResponse)
def saved_view_update(request: Request, view_id: int, payload: SavedViewUpdate) -> dict:
    body = payload.model_dump(mode="json", by_alias=True)
    return update_saved_view(get_config(request), view_id, body["config"])


@router.patch("/saved-views/{view_id}/rename", response_model=SavedViewResponse)
def saved_view_rename(request: Request, view_id: int, payload: SavedViewRename) -> dict:
    return rename_saved_view(get_config(request), view_id, payload.name)


@router.post("/saved-views/{view_id}/duplicate", response_model=SavedViewResponse)
def saved_view_duplicate(
    request: Request,
    view_id: int,
    payload: SavedViewDuplicate,
) -> dict:
    return duplicate_saved_view(
        get_config(request),
        view_id,
        name=payload.name,
        is_default=payload.is_default,
    )


@router.post("/saved-views/{view_id}/default", response_model=SavedViewResponse)
def saved_view_default(request: Request, view_id: int) -> dict:
    return set_default_saved_view(get_config(request), view_id)


@router.delete("/saved-views/{view_id}", response_model=SavedViewDeleteResponse)
def saved_view_delete(request: Request, view_id: int) -> dict:
    delete_saved_view(get_config(request), view_id)
    return {"deleted": True, "id": view_id}
