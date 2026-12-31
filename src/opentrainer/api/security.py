"""Local-only API middleware configuration."""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import PlainTextResponse

LOOPBACK_BIND_ADDRESSES = frozenset({"127.0.0.1", "localhost", "::1"})
LOCAL_HOSTS = LOOPBACK_BIND_ADDRESSES
DEV_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://[::1]:5173",
]
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; "
    "font-src 'self'; object-src 'none'; "
    "base-uri 'self'; frame-ancestors 'none'"
)


class LoopbackHostMiddleware:
    """Reject every Host header that is not an explicit loopback address.

    Starlette's TrustedHostMiddleware in the supported dependency range splits
    Host on the first colon and therefore cannot validate bracketed IPv6 safely.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in {"http", "websocket"}:
            host_header = Headers(scope=scope).get("host", "")
            if not _is_loopback_host_header(host_header):
                response = PlainTextResponse("Invalid host header", status_code=400)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def configure_security(app: FastAPI, *, dev_cors: bool = False) -> None:
    """Restrict host headers and opt-in development CORS to the local Vite app."""
    app.add_middleware(LoopbackHostMiddleware)
    if dev_cors:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=DEV_ORIGINS,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
            allow_headers=["Content-Type", "If-Match"],
        )

    @app.middleware("http")
    async def write_origin_guard(request, call_next):
        """Reject cross-site state changes before FastAPI validates or runs them."""
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            request_origin = _request_origin(request)
            if origin is not None and not _allowed_write_origin(
                origin,
                request_origin=request_origin,
                dev_cors=dev_cors,
            ):
                return JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "code": "origin_not_allowed",
                            "message": (
                                "The request Origin is not allowed for a state-changing "
                                "operation."
                            ),
                            "details": {},
                            "request_id": getattr(
                                request.state, "request_id", "unavailable"
                            ),
                        }
                    },
                )
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/assets/"):
            response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        elif request.url.path == "/" or (
            not request.url.path.startswith("/api/")
            and "." not in request.url.path.rsplit("/", 1)[-1]
        ):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response


def is_loopback_bind_address(value: str) -> bool:
    """Return whether a CLI bind value is an explicitly supported loopback."""

    return value.strip().lower() in LOOPBACK_BIND_ADDRESSES


def _is_loopback_host_header(value: str) -> bool:
    candidate = value.strip()
    # An unbracketed IPv6 literal is not a valid HTTP Host value, but accepting
    # the exact loopback literal keeps direct ASGI/test clients interoperable.
    if candidate == "::1":
        return True
    try:
        parsed = urlsplit(f"//{candidate}")
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return False
    if (
        not candidate
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or hostname is None
        or hostname.lower() not in LOCAL_HOSTS
    ):
        return False
    return port is None or 0 < port <= 65535


def _normalise_origin(value: str) -> str | None:
    try:
        parsed = urlsplit(value.strip())
        hostname = parsed.hostname
        port = parsed.port  # Validate malformed ports before accepting the origin.
    except ValueError:
        return None
    if (
        parsed.scheme not in {"http", "https"}
        or hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or hostname.lower() not in LOCAL_HOSTS
    ):
        return None
    canonical_host = hostname.lower()
    if ":" in canonical_host:
        canonical_host = f"[{canonical_host}]"
    if port is None or port == (80 if parsed.scheme == "http" else 443):
        return f"{parsed.scheme}://{canonical_host}"
    return f"{parsed.scheme}://{canonical_host}:{port}"


def _request_origin(request) -> str | None:
    """Return the canonical origin of the actual request URL."""
    parsed = urlsplit(str(request.url))
    if parsed.hostname is None:
        return None
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        return None
    netloc = host if port is None else f"{host}:{port}"
    return _normalise_origin(f"{parsed.scheme}://{netloc}")


def _allowed_write_origin(
    origin: str,
    *,
    request_origin: str | None = None,
    dev_cors: bool,
) -> bool:
    """Accept same-origin writes, plus the explicit Vite dev allowlist."""
    canonical = _normalise_origin(origin)
    if canonical is None:
        return False
    dev_origins = {_normalise_origin(value) for value in DEV_ORIGINS}
    if dev_cors and canonical in dev_origins:
        return True
    return request_origin is not None and canonical == _normalise_origin(request_origin)
