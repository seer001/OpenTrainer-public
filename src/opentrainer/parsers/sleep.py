"""Parse Garmin SLEEP FIT files (sleep stage segments).

The `sleep_level` message (mesg_num=275) is not in fitparse 1.2.0's bundled
profile, so fitparse exposes it as `unknown_275` with raw field def_nums:
- def_num 253 = timestamp (date_time)
- def_num 0   = sleep_level (enum)

We try both `sleep_level` (newer fitparse) and `unknown_275` (1.2.0).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import fitparse

_LEVEL_LABEL = {
    0: "unmeasurable",
    1: "awake",
    2: "light",
    3: "deep",
    4: "rem",
}
_LABEL_TO_INT = {v: k for k, v in _LEVEL_LABEL.items()}

# FIT def_num fallbacks for the unknown_275 representation
_TIMESTAMP_DEF_NUM = 253
_SLEEP_LEVEL_DEF_NUM = 0


def _fit_dt(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=UTC)
        return v.isoformat()
    return None


def _msg_fields(msg) -> dict:
    """Return a {name_or_def_num: value} dict; unknown fields keyed by def_num."""
    out: dict = {}
    for f in msg.fields:
        key = f.name if f.name else f.def_num
        out[key] = f.value
    return out


def _coerce_level(lv) -> int:
    if lv is None:
        return 0
    if isinstance(lv, str):
        return _LABEL_TO_INT.get(lv, 0)
    try:
        return int(lv)
    except (TypeError, ValueError):
        return 0


def parse_sleep_levels(path: Path) -> list[dict]:
    """Return chronological list of sleep level segments.

    Each item: {start_time, sleep_level (int), label}.
    Duration of each segment = next segment's start - this segment's start.
    """
    ff = fitparse.FitFile(str(path))
    ff.parse()
    out: list[dict] = []
    for name in ("sleep_level", "unknown_275"):
        for msg in ff.get_messages(name):
            d = _msg_fields(msg)
            ts_val = d.get("timestamp") or d.get(_TIMESTAMP_DEF_NUM)
            lv_val = d.get("sleep_level")
            if lv_val is None:
                lv_val = d.get(_SLEEP_LEVEL_DEF_NUM)
            ts = _fit_dt(ts_val)
            if ts is None or lv_val is None:
                continue
            lv_int = _coerce_level(lv_val)
            out.append({
                "start_time": ts,
                "sleep_level": lv_int,
                "label": _LEVEL_LABEL.get(lv_int, "unknown"),
            })
    out.sort(key=lambda s: s["start_time"])
    return out


def aggregate_sleep_durations(segments: list[dict]) -> dict[str, float]:
    """From level segments compute total seconds per stage.

    Returns an empty dict for empty input; otherwise keys
    deep / light / rem / awake / unmeasurable always present (0 if absent).
    The final segment has no boundary and contributes nothing.
    """
    if not segments:
        return {}
    totals = {"deep": 0.0, "light": 0.0, "rem": 0.0, "awake": 0.0, "unmeasurable": 0.0}
    for i, seg in enumerate(segments):
        if i + 1 >= len(segments):
            break  # last segment has no duration boundary
        start = datetime.fromisoformat(seg["start_time"])
        nxt = datetime.fromisoformat(segments[i + 1]["start_time"])
        dur = (nxt - start).total_seconds()
        label = seg["label"]
        if label in totals:
            totals[label] += dur
    return totals
