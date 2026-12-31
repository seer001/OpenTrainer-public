"""Equipment category and item CRUD routes."""

from __future__ import annotations

from fastapi import APIRouter, Request

from opentrainer.api.deps import get_config
from opentrainer.api.repositories.equipment import (
    create_category,
    create_item,
    list_categories,
    list_items,
    patch_category,
    patch_item,
)
from opentrainer.api.schemas.equipment import (
    EquipmentCategoriesResponse,
    EquipmentCategoryCreate,
    EquipmentCategoryPatch,
    EquipmentCategoryResponse,
    EquipmentItemCreate,
    EquipmentItemPatch,
    EquipmentListResponse,
    EquipmentResponse,
)

router = APIRouter(prefix="/api/v1/equipment", tags=["equipment"])


@router.get("/categories", response_model=EquipmentCategoriesResponse)
def categories(request: Request) -> dict:
    return list_categories(get_config(request))


@router.post("/categories", response_model=EquipmentCategoryResponse)
def category_create(request: Request, payload: EquipmentCategoryCreate) -> dict:
    return create_category(get_config(request), payload.model_dump())


@router.patch("/categories/{category_id}", response_model=EquipmentCategoryResponse)
def category_patch(request: Request, category_id: int, payload: EquipmentCategoryPatch) -> dict:
    return patch_category(get_config(request), category_id, payload.model_dump(exclude_unset=True))


@router.get("/items", response_model=EquipmentListResponse)
def items(request: Request) -> dict:
    return list_items(get_config(request))


@router.post("/items", response_model=EquipmentResponse)
def item_create(request: Request, payload: EquipmentItemCreate) -> dict:
    return create_item(get_config(request), payload.model_dump(mode="json"))


@router.patch("/items/{item_id}", response_model=EquipmentResponse)
def item_patch(request: Request, item_id: int, payload: EquipmentItemPatch) -> dict:
    return patch_item(
        get_config(request),
        item_id,
        payload.model_dump(mode="json", exclude_unset=True),
    )
