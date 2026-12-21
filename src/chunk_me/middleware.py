"""HTTP security headers, request ID binding, body-size limits, and middleware wiring."""

import re
from collections.abc import Awaitable, Callable
from uuid import uuid4

import structlog
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from chunk_me.core.config import Settings
from chunk_me.schemas.results import MAX_EXPERIMENT_META_BYTES, MAX_REPORT_PAYLOAD_BYTES

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")


def build_csp_header(settings: Settings) -> str:
    """Build Content-Security-Policy respecting ``allow_iframe_embedding``."""
    directives = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    if not settings.allow_iframe_embedding:
        return f"{directives}; frame-ancestors 'none'"
    return directives


def apply_security_headers(
    response: Response,
    settings: Settings,
    request_id: str,
    path: str,
) -> None:
    """Attach standard HTTP security, iframe, and transport headers."""
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    )
    if not (settings.app_env != "production" and path in {"/docs", "/redoc"}):
        response.headers["Content-Security-Policy"] = build_csp_header(settings)
    if not settings.allow_iframe_embedding:
        response.headers["X-Frame-Options"] = "DENY"
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"


def resolve_request_id(raw: str | None) -> str:
    """Accept bounded alphanumeric/token ``X-Request-ID`` headers or mint a fresh UUID."""
    if raw:
        candidate = raw.strip()
        if _SAFE_REQUEST_ID_RE.match(candidate):
            return candidate
    return uuid4().hex


class PostBodyLimitMiddleware:
    """Pure ASGI middleware enforcing POST body size limits on Content-Length & chunked streams."""

    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        self.app = app
        self._settings = settings

    @staticmethod
    def _rule_for_request(path: str, settings: Settings) -> tuple[int, str] | None:
        limits: dict[str, tuple[int, str]] = {
            "/api/v1/documents/upload": (
                settings.max_upload_bytes + 1_048_576,
                (
                    "Request body exceeds maximum allowed limit "
                    f"({settings.max_upload_bytes} bytes)."
                ),
            ),
            "/api/v1/results": (
                MAX_REPORT_PAYLOAD_BYTES + MAX_EXPERIMENT_META_BYTES,
                "Benchmark report payload exceeds the 10 MiB limit.",
            ),
        }
        return limits.get(path)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        app_obj = scope.get("app")
        state_settings = getattr(getattr(app_obj, "state", None), "settings", None)
        active_settings = state_settings if isinstance(state_settings, Settings) else self._settings
        rule = self._rule_for_request(str(scope.get("path", "")), active_settings)
        if rule is None:
            await self.app(scope, receive, send)
            return

        max_bytes, detail = rule
        raw_content_length: bytes | None = None
        for header_name, header_value in scope.get("headers", ()):
            if header_name.lower() == b"content-length":
                raw_content_length = header_value
                break

        if raw_content_length is not None:
            try:
                content_length = int(raw_content_length.decode("ascii"))
            except (UnicodeDecodeError, ValueError):
                content_length = -1
            if content_length > max_bytes:
                early = JSONResponse(status_code=413, content={"detail": detail})
                await early(scope, receive, send)
                return

        total_bytes = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal total_bytes
            message = await receive()
            if message.get("type") == "http.request":
                body = message.get("body", b"")
                if isinstance(body, (bytes, bytearray)):
                    total_bytes += len(body)
                    if total_bytes > max_bytes:
                        # Raise HTTPException so FastAPI's body parser re-raises it instead of
                        # wrapping a generic Exception into HTTP 400.
                        raise HTTPException(status_code=413, detail=detail)
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except HTTPException as exc:
            if not response_started:
                too_large = JSONResponse(
                    status_code=exc.status_code,
                    content={"detail": exc.detail},
                )
                await too_large(scope, receive, send)
            else:
                raise


def register_middlewares(application: FastAPI, settings: Settings) -> None:
    """Register the exact Starlette LIFO middleware stack (innermost -> outermost)."""
    application.add_middleware(PostBodyLimitMiddleware, settings=settings)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=[
            "X-Request-ID",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Degraded",
        ],
    )
    application.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=6)

    @application.middleware("http")
    async def request_context_and_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = resolve_request_id(request.headers.get("X-Request-ID"))
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )
        try:
            response = await call_next(request)
            apply_security_headers(
                response,
                settings,
                request_id,
                request.url.path,
            )
            rate_limit_headers = getattr(request.state, "rate_limit_headers", None)
            if isinstance(rate_limit_headers, dict):
                for header_name, header_value in rate_limit_headers.items():
                    response.headers[str(header_name)] = str(header_value)
            return response
        finally:
            structlog.contextvars.clear_contextvars()
