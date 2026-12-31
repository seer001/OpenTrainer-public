"""FIT file discovery on USB-mounted Garmin watch.

A Garmin watch in USB mass-storage mode exposes `/Volumes/GARMIN/` with:
  Activity/   — workouts
  Monitor/    — daily metrics
  Sleep/      — sleep sessions
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

FitKind = Literal["activity", "monitor", "sleep", "unknown"]

_KIND_BY_DIR = {
    "Activity": "activity",
    "Monitor": "monitor",
    "Sleep": "sleep",
}


@dataclass(frozen=True)
class FitFile:
    path: Path
    kind: FitKind


def find_mount(candidates: list[Path]) -> Path | None:
    for c in candidates:
        if c.exists() and c.is_dir():
            return c
    return None


def iter_fit_files(mount: Path) -> Iterator[FitFile]:
    for subdir, kind in _KIND_BY_DIR.items():
        d = mount / subdir
        if not d.exists():
            continue
        for p in sorted(d.rglob("*.fit")):
            yield FitFile(path=p, kind=kind)  # type: ignore[arg-type]


def hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
