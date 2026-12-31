"""Equipment API contracts."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class EquipmentCategoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    selection_mode: Literal["single", "multiple"] = "single"
    sports: list[str] = Field(default_factory=list)


class EquipmentCategoryPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    selection_mode: Literal["single", "multiple"] | None = None
    sports: list[str] | None = None


class EquipmentItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=120)
    brand: str | None = None
    initial_distance_m: float = Field(default=0.0, ge=0)
    max_distance_m: float | None = Field(default=None, ge=0)
    max_duration_s: float | None = Field(default=None, ge=0)
    purchased_at: date | None = None
    notes: str | None = None
    default_sports: list[str] = Field(default_factory=list)


class EquipmentItemPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    brand: str | None = None
    active: bool | None = None
    retired_at: str | None = None
    max_distance_m: float | None = Field(default=None, ge=0)
    max_duration_s: float | None = Field(default=None, ge=0)
    purchased_at: date | None = None
    notes: str | None = None
    default_sports: list[str] | None = None


class EquipmentResponse(BaseModel):
    id: int
    category_id: int | None = None
    category: str | None = None
    name: str
    brand: str | None = None
    active: bool = True
    initial_distance_m: float | None = None
    activity_distance_m: float = 0.0
    total_distance_m: float = 0.0
    activity_duration_s: float = 0.0
    total_duration_s: float = 0.0
    max_distance_m: float | None = None
    max_duration_s: float | None = None
    purchased_at: date | None = None
    retired_at: str | None = None
    notes: str | None = None
    default_sports: list[str] = Field(default_factory=list)


class EquipmentCategoryResponse(BaseModel):
    id: int
    name: str
    selection_mode: Literal["single", "multiple"]
    sports: list[str]
    items: list[EquipmentResponse]


class EquipmentCategoriesResponse(BaseModel):
    items: list[EquipmentCategoryResponse]


class EquipmentListResponse(BaseModel):
    items: list[EquipmentResponse]
