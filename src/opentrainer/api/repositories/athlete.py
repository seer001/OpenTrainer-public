"""Athlete profile persistence.

The profile used to exist only in `config.toml`, which meant it could not be
edited from the dashboard, was not carried by database backups, and did not
replay from the archive. It is now data, with config.toml retained as a
fallback so existing installations keep working unchanged.

Resolution order is DB → config.toml → derived from the athlete's own data.
Each layer only answers what the one before it left blank.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from typing import Any

from opentrainer.analysis.intensity import canonical_hr_cutpoints
from opentrainer.api.errors import ApiError
from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.config import AthleteConfig, Config

_COLUMNS = (
    "height_cm",
    "birth_date",
    "gender",
    "max_hr",
    "resting_hr",
    "hr_zones_json",
    "hr_zones_cycling_json",
)


def _zones(raw: Any) -> tuple[int, ...] | None:
    if raw is None:
        return None
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, list) or not parsed:
        return None
    try:
        cutpoints, _legacy = canonical_hr_cutpoints(parsed)
        return tuple(int(value) for value in cutpoints)
    except (TypeError, ValueError):
        return None


def load_profile(config: Config) -> dict[str, Any]:
    """The stored profile, or an all-null profile when nothing was ever set."""
    with closing(sqlite3.connect(config.db_path)) as conn, conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            f"SELECT {', '.join(_COLUMNS)}, updated_at FROM athlete_profile WHERE id = 1"
        ).fetchone()
    if row is None:
        return {column: None for column in (*_COLUMNS, "updated_at")}
    return dict(row)


def save_profile(config: Config, patch: dict[str, Any]) -> dict[str, Any]:
    """Replace the stated profile. Absent keys are cleared, not preserved.

    A PUT states the whole profile: leaving a field out is how the athlete says
    "I no longer state this", which hands the question back to config.toml or
    to derivation. A partial merge would make clearing a value impossible.
    """
    birth_date = patch.get("birth_date")
    if isinstance(birth_date, date):
        birth_date = birth_date.isoformat()
    values = {
        "height_cm": patch.get("height_cm"),
        "birth_date": birth_date,
        "gender": patch.get("gender"),
        "max_hr": patch.get("max_hr"),
        "resting_hr": patch.get("resting_hr"),
        "hr_zones_json": _dump_zones(patch.get("hr_zones")),
        "hr_zones_cycling_json": _dump_zones(patch.get("hr_zones_cycling")),
    }
    if values["max_hr"] and values["resting_hr"] and values["resting_hr"] >= values["max_hr"]:
        raise ApiError(
            "invalid_athlete_profile",
            "Resting heart rate must be below maximum heart rate.",
            status_code=400,
        )
    now = datetime.now(UTC).isoformat()
    with closing(sqlite3.connect(config.db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            f"""
            INSERT INTO athlete_profile (id, {", ".join(_COLUMNS)}, updated_at)
            VALUES (1, {", ".join("?" for _ in _COLUMNS)}, ?)
            ON CONFLICT(id) DO UPDATE SET
                {", ".join(f"{c} = excluded.{c}" for c in _COLUMNS)},
                updated_at = excluded.updated_at
            """,
            (*(values[column] for column in _COLUMNS), now),
        )
        record_local_event(
            conn,
            aggregate_type="athlete_profile",
            aggregate_key="athlete_profile:1",
            event_type="athlete_profile.updated",
            projection_table="athlete_profile",
            projection_key={"id": 1},
            projection_values={**values, "updated_at": now},
            details={"source": "local_api"},
        )
        conn.commit()
    return load_profile(config)


def _dump_zones(value: Any) -> str | None:
    if not value:
        return None
    cutpoints, _legacy = canonical_hr_cutpoints(value)
    return json.dumps([int(bound) for bound in cutpoints], separators=(",", ":"))


def resolve_athlete_config(config: Config) -> AthleteConfig:
    """Merge the stored profile over config.toml for the analysis layer.

    Only stated values win. A profile field left blank falls through to
    config.toml, and anything neither of them states is still derived from the
    athlete's own activities and wellness by `analysis.athlete`.
    """
    stored = load_profile(config)
    fallback = config.athlete or AthleteConfig()
    birth_year = fallback.birth_year
    if stored.get("birth_date"):
        # A stored-but-unparseable date falls through to config.toml rather than
        # failing the whole analysis run over one malformed profile field.
        with contextlib.suppress(ValueError):
            birth_year = date.fromisoformat(str(stored["birth_date"])).year
    return AthleteConfig(
        max_hr=stored.get("max_hr") or fallback.max_hr,
        gender=stored.get("gender") or fallback.gender,
        birth_year=birth_year,
        resting_hr=stored.get("resting_hr") or fallback.resting_hr,
        hr_zones=_zones(stored.get("hr_zones_json")) or fallback.hr_zones,
        hr_zones_cycling=(_zones(stored.get("hr_zones_cycling_json")) or fallback.hr_zones_cycling),
    )


def stated_height_cm(config: Config) -> float | None:
    """Height, or None. Used to derive BMI when a scale did not report one."""
    value = load_profile(config).get("height_cm")
    return float(value) if value else None


def profile_resource(
    config: Config,
    *,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """The stored profile plus what the analysis layer will actually use.

    The two differ whenever a value comes from config.toml or is derived from
    the athlete's own activities, and the UI needs to be able to say which.
    """
    from opentrainer.analysis import athlete as analysis_athlete
    from opentrainer.analysis import db as analysis_db

    stored = load_profile(config)
    # The genuinely effective profile also folds in values derived from the
    # athlete's own activities and wellness — an observed max HR, a median
    # resting HR. Resolving only the config merge here would report None for
    # fields the analysis layer will happily answer.
    resolved = analysis_athlete.resolve_profile(
        analysis_db.load_activities(config),
        analysis_db.load_wellness(config),
        resolve_athlete_config(config),
    )
    return {
        "height_cm": stored.get("height_cm"),
        "birth_date": stored.get("birth_date"),
        "gender": stored.get("gender"),
        "max_hr": stored.get("max_hr"),
        "resting_hr": stored.get("resting_hr"),
        "hr_zones": list(_zones(stored.get("hr_zones_json")) or ()) or None,
        "hr_zones_cycling": list(_zones(stored.get("hr_zones_cycling_json")) or ()) or None,
        "updated_at": stored.get("updated_at"),
        "warnings": warnings or [],
        "effective": {
            "max_hr": resolved.max_hr,
            "gender": resolved.gender,
            "birth_year": resolved.birth_year,
            "resting_hr": resolved.resting_hr_default,
            "hr_zones": list(resolved.hr_zone_bounds) if resolved.hr_zone_bounds else None,
            "hr_zone_source": resolved.hr_zone_source,
            "hr_zones_cycling": (
                list(resolved.hr_zone_bounds_cycling) if resolved.hr_zone_bounds_cycling else None
            ),
        },
    }
