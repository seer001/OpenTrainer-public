"""Request dependencies; configuration is resolved lazily, never at import time."""

from __future__ import annotations

from fastapi import Request

from opentrainer.api.repositories.common import require_api_schema
from opentrainer.config import Config, load_config


def get_config(request: Request) -> Config:
    config = getattr(request.app.state, "config", None)
    if config is None:
        config = load_config()
        request.app.state.config = config
    return config


def require_exact_api_schema(request: Request) -> int:
    """Fail closed for every router registered as a data API.

    ``create_app`` attaches this dependency to every DB-backed router in one
    place.  Health/provenance, OpenAPI, and SPA/static routes are registered
    separately so they remain available during an upgrade or rollback.
    """

    return require_api_schema(get_config(request))
