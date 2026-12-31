"""Parse Garmin MONITOR FIT files (daily HR / stress / respiration samples).

A MONITOR FIT typically contains many `monitoring` messages (one every ~30s)
with timestamp + activity_type + current_activity_type_intensity, and
optionally HR samples in `monitoring_hr_data`, plus `stress_level` messages.

`monitoring_hr_data` (mesg_num=211) and `respiration_rate` (mesg_num=297) are
not in fitparse 1.2.0's bundled profile, so fitparse exposes them as
`unknown_211` / `unknown_297`. We try both the friendly and the unknown name.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import fitparse


def _fit_dt(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=UTC)
        return v.isoformat()
    return None


def _msg_fields(msg) -> dict:
    """Return a {name_or_def_num: value} dict from a fitparse message.

    For unknown messages fitparse leaves `name` as None and only `def_num`
    is set; we key by `def_num` so callers can lookup by FIT field number.
    """
    out: dict = {}
    for f in msg.fields:
        key = f.name if f.name else f.def_num
        out[key] = f.value
    return out


def _iter_named(ff: fitparse.FitFile, *names: str):
    """Yield messages whose `name` matches any of `names`."""
    for name in names:
        yield from ff.get_messages(name)


def parse_monitor_hr(path: Path) -> Iterator[tuple[str, int]]:
    """Yield (timestamp, heart_rate) tuples from monitoring messages."""
    ff = fitparse.FitFile(str(path))
    ff.parse()
    for msg in ff.get_messages("monitoring"):
        d = _msg_fields(msg)
        ts = _fit_dt(d.get("timestamp"))
        hr = d.get("heart_rate")
        if ts and hr is not None:
            yield ts, int(hr)
    # `monitoring_hr_data` is mesg_num 211; fitparse 1.2.0 surfaces it as
    # unknown_211. Try both names so newer fitparse releases work too.
    for msg in _iter_named(ff, "monitoring_hr_data", "unknown_211"):
        d = _msg_fields(msg)
        ts = _fit_dt(d.get("timestamp"))
        hr = d.get("heart_rate")
        if ts and hr is not None:
            yield ts, int(hr)


def parse_monitor_stress(path: Path) -> Iterator[tuple[str, int]]:
    """Yield (timestamp, stress_level) from stress_level messages."""
    ff = fitparse.FitFile(str(path))
    ff.parse()
    for msg in ff.get_messages("stress_level"):
        d = _msg_fields(msg)
        ts = _fit_dt(d.get("stress_level_time") or d.get("timestamp"))
        v = d.get("stress_level_value")
        if ts and v is not None and v >= 0:  # negative = invalid sample
            yield ts, int(v)


def parse_monitor_respiration(path: Path) -> Iterator[tuple[str, float]]:
    """Yield (timestamp, breaths_per_min) — currently no DB table; reserved."""
    ff = fitparse.FitFile(str(path))
    ff.parse()
    for msg in _iter_named(ff, "respiration_rate", "unknown_297"):
        d = _msg_fields(msg)
        ts = _fit_dt(d.get("timestamp"))
        v = d.get("respiration_rate")
        if ts and v is not None and v > 0:
            yield ts, float(v)
