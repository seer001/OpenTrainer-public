"""Parse Garmin HRV JSON into hrv_nightly row dict."""

from __future__ import annotations

from typing import Any


def parse_hrv_nightly(data: dict[str, Any]) -> dict[str, Any]:
    """Map Garmin HRV payload to an `hrv_nightly` row.

    Real payloads wrap the summary in `hrvSummary`. Older hand-crafted
    fixtures put the same fields at the top level, so we fall back to that
    shape when `hrvSummary` is absent.
    """
    s = data.get("hrvSummary") or data
    return {
        "date": s.get("calendarDate"),
        "status": s.get("status"),
        "weekly_avg_ms": s.get("weeklyAvg"),
        "last_night_avg_ms": s.get("lastNightAvg"),
        "last_night_5min_high_ms": s.get("lastNight5MinHigh"),
    }
