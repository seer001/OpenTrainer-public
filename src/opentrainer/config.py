"""Configuration loader. Resolves paths and validates required fields."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class AthleteConfig:
    """Optional athlete profile for HR-based metrics (TRIMP, zones).

    All fields optional — the analysis layer auto-derives sensible values from
    the data when absent (see opentrainer.analysis.athlete).
    """

    max_hr: int | None = None
    gender: str | None = None  # "male" | "female" — selects TRIMP k/b coefficients
    birth_year: int | None = None
    resting_hr: int | None = None  # fallback when a day has no daily_wellness rest HR
    hr_zones: tuple[int, ...] | None = None  # optional zone upper bounds
    hr_zones_cycling: tuple[int, ...] | None = None  # cycling-specific zone bounds


@dataclass(frozen=True)
class Config:
    config_path: Path
    data_dir: Path
    db_path: Path
    raw_dir: Path
    log_dir: Path
    garmin_email: str
    backfill_since: date
    daily_overlap_days: int
    fit_mount_candidates: list[Path]
    athlete: AthleteConfig
    # Optional explicit location for the operational DB/raw/manifest backup
    # sets.  Installed deployments may keep this outside ``data_dir``.
    backup_dir: Path | None = None


def _resolve(base: Path, value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else (base / p).resolve()


def load_config(path: Path | None = None) -> Config:
    if path is None:
        env = os.environ.get("OPENTRAINER_CONFIG")
        path = Path(env) if env else Path.cwd() / "config.toml"
    if not path.exists():
        raise FileNotFoundError(f"Config not found: {path}")

    with path.open("rb") as f:
        try:
            raw = tomllib.load(f)
        except tomllib.TOMLDecodeError as exc:
            # A Windows path pasted into a double-quoted TOML string is the
            # overwhelmingly likely cause: `"C:\Users\..."` makes TOML read
            # `\U` as a unicode escape and fail with "Invalid hex value",
            # which says nothing about paths.
            hint = ""
            if "hex" in str(exc) or "escape" in str(exc):
                hint = (
                    "\n\nIf a path contains backslashes, use forward slashes "
                    "(C:/Users/you/opentrainer) or a single-quoted TOML literal "
                    "string ('C:\\Users\\you\\opentrainer'). Backslashes "
                    "inside double quotes are escape sequences."
                )
            raise ValueError(f"Could not parse {path}: {exc}{hint}") from exc

    for section in ("paths", "garmin", "sync", "fit"):
        if section not in raw:
            raise ValueError(f"Missing required section [{section}] in {path}")

    base = path.parent
    paths = raw["paths"]
    garmin = raw["garmin"]
    sync = raw["sync"]
    fit = raw["fit"]
    backup_value = os.environ.get("OPENTRAINER_BACKUP_DIR") or paths.get(
        "backup_dir"
    )

    # [athlete] is optional — absence yields an all-None profile (auto-derived later).
    ath = raw.get("athlete", {})
    athlete = AthleteConfig(
        max_hr=ath.get("max_hr"),
        gender=ath.get("gender"),
        birth_year=ath.get("birth_year"),
        resting_hr=ath.get("resting_hr"),
        hr_zones=tuple(ath["hr_zones"]) if "hr_zones" in ath else None,
        hr_zones_cycling=tuple(ath["hr_zones_cycling"]) if "hr_zones_cycling" in ath else None,
    )

    return Config(
        config_path=path,
        data_dir=_resolve(base, paths["data_dir"]),
        db_path=_resolve(base, paths["db_path"]),
        raw_dir=_resolve(base, paths["raw_dir"]),
        log_dir=_resolve(base, paths["log_dir"]),
        garmin_email=garmin["email"],
        backfill_since=date.fromisoformat(sync["backfill_since"]),
        daily_overlap_days=int(sync["daily_overlap_days"]),
        fit_mount_candidates=[Path(p) for p in fit["mount_candidates"]],
        athlete=athlete,
        backup_dir=_resolve(base, backup_value) if backup_value else None,
    )
