"""Typed contracts for activity metadata and filter options."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ActivityTypeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    sport: str | None = Field(default=None, max_length=80)
    color: str | None = Field(default=None, max_length=32)
    sort_order: int = Field(default=0, ge=-10_000, le=10_000)


class ActivityTypePatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=120)
    sport: str | None = Field(default=None, max_length=80)
    color: str | None = Field(default=None, max_length=32)
    active: bool | None = None
    sort_order: int | None = Field(default=None, ge=-10_000, le=10_000)

    @model_validator(mode="after")
    def patch_is_non_empty_and_non_nullable(self) -> ActivityTypePatch:
        if not self.model_fields_set:
            raise ValueError("at least one activity type field is required")
        for field in ("name", "active", "sort_order"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ActivityTypeResponse(BaseModel):
    id: int
    name: str
    sport: str | None = None
    color: str | None = None
    active: bool
    sort_order: int
    usage_count: int = Field(ge=0)
    created_at: str


class ActivityTypesResponse(BaseModel):
    items: list[ActivityTypeResponse]


class TagCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    color: str | None = Field(default=None, max_length=32)


class TagPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=120)
    color: str | None = Field(default=None, max_length=32)
    active: bool | None = None

    @model_validator(mode="after")
    def patch_is_non_empty_and_non_nullable(self) -> TagPatch:
        if not self.model_fields_set:
            raise ValueError("at least one tag field is required")
        for field in ("name", "active"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class TagResponse(BaseModel):
    id: int
    name: str
    color: str | None = None
    active: bool
    usage_count: int = Field(ge=0)
    created_at: str


class TagsResponse(BaseModel):
    items: list[TagResponse]


class MetadataDeleteResponse(BaseModel):
    id: int
    disposition: Literal["deleted", "archived"]
    active: bool | None = None
    usage_count: int = Field(ge=0)


class EquipmentFilterOption(BaseModel):
    id: int
    name: str
    category: str
    brand: str | None = None
    selection_mode: Literal["single", "multiple"]


class ActivityFilterOptionsResponse(BaseModel):
    sports: list[str]
    activity_types: list[ActivityTypeResponse]
    tags: list[TagResponse]
    equipment: list[EquipmentFilterOption]
