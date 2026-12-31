"""FastAPI application factory for the local-first v1 API."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from opentrainer.api.deps import require_exact_api_schema
from opentrainer.api.errors import ApiError, error_response
from opentrainer.api.routers.activities import router as activities_router
from opentrainer.api.routers.analysis import router as analysis_router
from opentrainer.api.routers.equipment import router as equipment_router
from opentrainer.api.routers.imports import router as imports_router
from opentrainer.api.routers.knowledge import router as knowledge_router
from opentrainer.api.routers.metadata import router as metadata_router
from opentrainer.api.routers.planning import router as planning_router
from opentrainer.api.routers.reports import router as reports_router
from opentrainer.api.routers.settings import router as settings_router
from opentrainer.api.routers.sync import router as sync_router
from opentrainer.api.routers.system import router as system_router
from opentrainer.api.security import configure_security
from opentrainer.config import Config

API_TITLE = "Garmin Tracker API"
API_VERSION = "1.0.0"
API_DESCRIPTION = "Local-first Garmin training analytics API."
WEB_DIST = Path(__file__).resolve().parents[1] / "web_dist"
logger = logging.getLogger(__name__)


def _mount_web(app: FastAPI, web_root: Path) -> None:
    """Serve the optional bundled SPA without ever swallowing API paths."""
    web_root = web_root.resolve()
    index = web_root / "index.html"
    if not index.is_file():
        return
    assets = web_root / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="web-assets")

    @app.get("/", include_in_schema=False)
    async def web_index() -> FileResponse:
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    @app.get("/{path:path}", include_in_schema=False)
    async def web_spa(path: str) -> FileResponse:
        if path == "" or path.startswith("api/"):
            raise StarletteHTTPException(status_code=404, detail="Not Found")

        # The path converter receives a URL-decoded path on current Starlette
        # versions, but reject encoded/separator variants as well.  A missing
        # asset must not be turned into the SPA shell: that masks traversal
        # attempts and makes broken static paths look successful.
        if "%" in path or "//" in path or any(part in {".", ".."} for part in path.split("/")):
            raise StarletteHTTPException(status_code=404, detail="Not Found")

        requested = (web_root / path).resolve()
        try:
            requested.relative_to(web_root)
        except ValueError:
            raise StarletteHTTPException(status_code=404, detail="Not Found") from None

        if requested.is_file():
            return FileResponse(requested)

        # File-like paths are expected to be real static files.  Only routes
        # without an extension are client-side SPA deep links.
        if Path(path).name.rsplit(".", 1)[-1] != Path(path).name:
            raise StarletteHTTPException(status_code=404, detail="Not Found")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def create_app(
    config: Config | None = None,
    *,
    dev_cors: bool = False,
    web_root: Path | None = None,
) -> FastAPI:
    """Create an API app; config injection keeps tests isolated and deterministic."""
    app = FastAPI(
        title=API_TITLE,
        version=API_VERSION,
        description=API_DESCRIPTION,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        redoc_url="/api/v1/redoc",
    )
    app.state.config = config
    # Production uses the packaged directory. Tests and disposable development
    # servers may inject an already-built Vite directory without copying
    # generated files into ``src``.
    app.state.web_root = (WEB_DIST if web_root is None else web_root).resolve()
    configure_security(app, dev_cors=dev_cors)

    @app.middleware("http")
    async def request_id_middleware(
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    app.include_router(system_router)
    # The evidence corpus ships with the code, so it needs no schema guard and
    # stays readable while the database is mid-migration.
    app.include_router(knowledge_router)
    schema_guard = [Depends(require_exact_api_schema)]
    # Static activity subpaths must be registered before /activities/{activity_id}.
    app.include_router(metadata_router, dependencies=schema_guard)
    app.include_router(activities_router, dependencies=schema_guard)
    app.include_router(analysis_router, dependencies=schema_guard)
    app.include_router(reports_router, dependencies=schema_guard)
    app.include_router(planning_router, dependencies=schema_guard)
    app.include_router(equipment_router, dependencies=schema_guard)
    app.include_router(imports_router, dependencies=schema_guard)
    app.include_router(settings_router, dependencies=schema_guard)
    app.include_router(sync_router, dependencies=schema_guard)
    _mount_web(app, app.state.web_root)

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
        return error_response(
            exc.code,
            exc.message,
            status_code=exc.status_code,
            details=exc.details,
            request_id=request.state.request_id,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return error_response(
            "validation_error",
            "Request validation failed.",
            status_code=422,
            details={"errors": exc.errors()},
            request_id=request.state.request_id,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "not_found" if exc.status_code == 404 else "http_error"
        return error_response(
            code,
            str(exc.detail),
            status_code=exc.status_code,
            details={},
            request_id=request.state.request_id,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        request_id = request.state.request_id
        logger.exception("Unhandled API error request_id=%s", request_id, exc_info=exc)
        return error_response(
            "internal_error",
            "An unexpected local API error occurred.",
            status_code=500,
            details={},
            request_id=request_id,
        )

    return app
