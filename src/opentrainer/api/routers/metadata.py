"""Typed activity metadata and filter-option routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request

from opentrainer.api.deps import get_config
from opentrainer.api.repositories.metadata import (
    activity_filter_options,
    create_activity_type,
    create_tag,
    delete_activity_type,
    delete_tag,
    get_activity_type,
    get_tag,
    list_activity_types,
    list_tags,
    patch_activity_type,
    patch_tag,
)
from opentrainer.api.schemas.metadata import (
    ActivityFilterOptionsResponse,
    ActivityTypeCreate,
    ActivityTypePatch,
    ActivityTypeResponse,
    ActivityTypesResponse,
    MetadataDeleteResponse,
    TagCreate,
    TagPatch,
    TagResponse,
    TagsResponse,
)

router = APIRouter(prefix="/api/v1", tags=["metadata"])


@router.get("/activities/filter-options", response_model=ActivityFilterOptionsResponse)
def filter_options(request: Request) -> dict:
    return activity_filter_options(get_config(request))


@router.get("/activity-types", response_model=ActivityTypesResponse)
def activity_types(
    request: Request,
    include_archived: Annotated[bool, Query()] = False,
) -> dict:
    return list_activity_types(
        get_config(request),
        include_archived=include_archived,
    )


@router.get("/activity-types/{activity_type_id}", response_model=ActivityTypeResponse)
def activity_type_detail(request: Request, activity_type_id: int) -> dict:
    return get_activity_type(get_config(request), activity_type_id)


@router.post("/activity-types", response_model=ActivityTypeResponse)
def activity_type_create(request: Request, payload: ActivityTypeCreate) -> dict:
    return create_activity_type(get_config(request), payload.model_dump())


@router.patch("/activity-types/{activity_type_id}", response_model=ActivityTypeResponse)
def activity_type_patch(
    request: Request,
    activity_type_id: int,
    payload: ActivityTypePatch,
) -> dict:
    return patch_activity_type(
        get_config(request),
        activity_type_id,
        payload.model_dump(exclude_unset=True),
    )


@router.delete("/activity-types/{activity_type_id}", response_model=MetadataDeleteResponse)
def activity_type_delete(request: Request, activity_type_id: int) -> dict:
    return delete_activity_type(get_config(request), activity_type_id)


@router.get("/tags", response_model=TagsResponse)
def tags(
    request: Request,
    include_archived: Annotated[bool, Query()] = False,
) -> dict:
    return list_tags(get_config(request), include_archived=include_archived)


@router.get("/tags/{tag_id}", response_model=TagResponse)
def tag_detail(request: Request, tag_id: int) -> dict:
    return get_tag(get_config(request), tag_id)


@router.post("/tags", response_model=TagResponse)
def tag_create(request: Request, payload: TagCreate) -> dict:
    return create_tag(get_config(request), payload.model_dump())


@router.patch("/tags/{tag_id}", response_model=TagResponse)
def tag_patch(request: Request, tag_id: int, payload: TagPatch) -> dict:
    return patch_tag(
        get_config(request),
        tag_id,
        payload.model_dump(exclude_unset=True),
    )


@router.delete("/tags/{tag_id}", response_model=MetadataDeleteResponse)
def tag_delete(request: Request, tag_id: int) -> dict:
    return delete_tag(get_config(request), tag_id)
