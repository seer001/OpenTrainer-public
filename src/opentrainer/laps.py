"""Canonical lap classification shared by ingestion and read models.

Garmin split payloads can contain button/event rows that look like laps but
have no meaningful distance or duration.  Preserve those rows as evidence,
while keeping them out of the default training view.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

LapKind = Literal["lap", "event", "unknown"]
LapQualityFlag = Literal[
    "ok",
    "zero_distance",
    "short_event",
    "missing_distance",
    "legacy_unclassified",
]

MIN_CANONICAL_LAP_DISTANCE_M = 10.0
MIN_CANONICAL_LAP_DURATION_S = 5.0


@dataclass(frozen=True)
class LapClassification:
    lap_kind: LapKind
    quality_flag: LapQualityFlag
    is_canonical: bool


def _finite_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float, str)):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def classify_lap(
    *,
    duration_s: object,
    distance_m: object,
) -> LapClassification:
    """Conservatively classify one lap using only durable numeric evidence."""

    distance = _finite_float(distance_m)
    duration = _finite_float(duration_s)
    if distance is None:
        return LapClassification("event", "missing_distance", False)
    if distance <= 0:
        return LapClassification("event", "zero_distance", False)
    if distance < MIN_CANONICAL_LAP_DISTANCE_M:
        return LapClassification("event", "short_event", False)
    if duration is not None and duration < MIN_CANONICAL_LAP_DURATION_S:
        return LapClassification("event", "short_event", False)
    return LapClassification("lap", "ok", True)


def effective_lap_classification(
    *,
    duration_s: object,
    distance_m: object,
    lap_kind: object = "unknown",
    quality_flag: object = "legacy_unclassified",
    is_canonical: object = True,
) -> LapClassification:
    """Combine stored provenance with a defensive legacy-data classification.

    Numeric evidence can always demote a row.  Explicitly non-canonical stored
    provenance is also respected.  Legacy/unclassified rows are promoted only
    when distance and duration pass the conservative thresholds.
    """

    numeric = classify_lap(duration_s=duration_s, distance_m=distance_m)
    if not numeric.is_canonical:
        return numeric

    stored_kind = str(lap_kind)
    stored_quality = str(quality_flag)
    stored_canonical = bool(is_canonical)
    if not stored_canonical or stored_kind == "event":
        quality: LapQualityFlag = (
            stored_quality  # type: ignore[assignment]
            if stored_quality
            in {"zero_distance", "short_event", "missing_distance"}
            else "short_event"
        )
        return LapClassification("event", quality, False)
    if stored_quality in {"zero_distance", "short_event", "missing_distance"}:
        return LapClassification("event", stored_quality, False)  # type: ignore[arg-type]
    return numeric


def lap_projection_values(
    lap: Mapping[str, Any],
    *,
    default_source: str,
) -> dict[str, Any]:
    """Return a projection-ready lap with immutable evidence metadata."""

    classification = effective_lap_classification(
        duration_s=lap.get("duration_s"),
        distance_m=lap.get("distance_m"),
        lap_kind=lap.get("lap_kind"),
        quality_flag=lap.get("quality_flag"),
        is_canonical=lap.get("is_canonical", True),
    )
    lap_index = lap.get("lap_index")
    source = str(lap.get("source") or default_source)
    return {
        **lap,
        "source": source,
        "source_lap_key": lap.get("source_lap_key")
        or (f"lap:{lap_index}" if lap_index is not None else None),
        "archive_capture_id": lap.get("archive_capture_id"),
        "lap_kind": classification.lap_kind,
        "quality_flag": classification.quality_flag,
        "is_canonical": int(classification.is_canonical),
    }
