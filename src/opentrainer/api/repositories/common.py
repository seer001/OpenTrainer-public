"""Shared fail-closed guards for DB-backed API repositories."""

from __future__ import annotations

from opentrainer.api.errors import ApiError
from opentrainer.config import Config
from opentrainer.db.migrate import current_version, required_schema_version


def require_api_schema(config: Config) -> int:
    """Require an exact schema/build match before reading or writing projections."""

    current = current_version(config.db_path)
    required = required_schema_version()
    if current == required:
        return current
    older = current < required
    raise ApiError(
        "schema_upgrade_required" if older else "application_upgrade_required",
        (
            "The database schema must be upgraded before this operation."
            if older
            else "This application build is older than the database schema."
        ),
        status_code=409,
        details={
            "current_schema_version": current,
            "required_schema_version": required,
            "maintenance": ("schema_upgrade_required" if older else "application_upgrade_required"),
        },
    )
