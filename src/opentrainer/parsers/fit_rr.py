"""Extract beat-to-beat R-R (milliseconds) from a FIT file.

Format-agnostic — R-R may arrive two ways depending on the Connect IQ recorder:
- standard FIT `hrv` message: a `time` field holding R-R intervals in SECONDS;
- developer fields whose name hints R-R (rr / hrv / interval / beat), values in
  seconds (0.25-2.0) or milliseconds (250-2000).

The dev-field path is a heuristic until confirmed against a real recording; we
accept only physiologically plausible values so noise/other fields are ignored.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from opentrainer.parsers.activity import _load_fit

_RR_NAME_HINTS = ("rr", "hrv", "interval", "beat")
_MS_MIN, _MS_MAX = 250.0, 2000.0
_SEC_MIN, _SEC_MAX = 0.25, 2.0


def _as_list(value: Any) -> list:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _to_ms(v: Any) -> float | None:
    """Coerce one value to plausible R-R milliseconds, or None if implausible."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if _SEC_MIN <= x <= _SEC_MAX:
        return x * 1000.0
    if _MS_MIN <= x <= _MS_MAX:
        return x
    return None


def _extract_rr(ff: Any) -> list[float]:
    """R-R in ms from a parsed FIT (fitparse FitFile or a compatible fake)."""
    # (a) standard hrv message — `time` is R-R in seconds.
    out: list[float] = []
    for msg in ff.get_messages("hrv"):
        for f in msg.fields:
            if f.name == "time":
                out.extend(
                    ms for v in _as_list(f.value) if (ms := _to_ms(v)) is not None
                )
    if out:
        return out

    # (b) developer fields hinting R-R, anywhere.
    for msg in ff.get_messages():
        fields = list(msg.fields) + list(getattr(msg, "dev_fields", []) or [])
        for f in fields:
            name = (f.name or "").lower()
            if not any(h in name for h in _RR_NAME_HINTS):
                continue
            for v in _as_list(f.value):
                ms = _to_ms(v)
                if ms is not None:
                    out.append(ms)
    return out


def parse_fit_rr(path: Path) -> list[float]:
    """R-R intervals (ms) from a FIT file on disk, or [] if none present."""
    return _extract_rr(_load_fit(path))
