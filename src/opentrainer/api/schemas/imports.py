"""Manual import API contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ImportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["fit", "gpx", "tcx"]
    status: Literal["imported", "duplicate", "repaired"]
    sha256: str
    activity_id: int | None = None
    duplicate_activity: bool = False
    raw_preserved: bool = True
