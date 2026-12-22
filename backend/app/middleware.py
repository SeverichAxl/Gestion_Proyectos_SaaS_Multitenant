"""Middlewares HTTP (Dia 4 sec. 7.1 y Dia 3 sec. 9).

Orden exterior -> interior:
RequestId -> AccessLog -> SecurityHeaders -> BodySizeLimit -> ContentType -> TrustedHost -> RateLimit(IP) -> SPA
"""
from __future__ import annotations

import re
import time
import uuid
from pathlib import Path
from urllib.parse import unquote

import structlog
from fastapi.responses import FileResponse
from starlette.datastructures import Headers
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.body_limit import MAX_BODY_SIZE_SCOPE_KEY, _RequestBodyTooLarge
from starlette.requests import Request
from starlette.responses import Response

from . import ratelimit
from .config import get_settings
from .errors import problem_response
from .metrics import (
    http_request_duration_seconds,
    http_requests_total,
    ratelimit_hits_total,
)

log = structlog.get_logger("app.http")

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "form-action 'self'"
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
RESERVED_PREFIXES = ("/api", "/health", "/metrics", "/docs", "/redoc", "/openapi.json")


def _rid(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _apply_security_headers(headers, path: str) -> None:
    """SEC-HD-01..05: cabeceras de seguridad, no-store en /api y CSP para la SPA."""
    if "server" in headers:
        del headers["server"]  # SEC-HD-05: sin cabecera Server
    headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "no-referrer")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if path.startswith("/api/"):
        headers.setdefault("Cache-Control", "no-store")
    content_type = (headers.get("content-type") or "").lower()
    if content_type.startswith("text/html") and not (
        path.startswith("/docs") or path.startswith("/redoc")
    ):
        headers.setdefault("Content-Security-Policy", CSP_POLICY)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Asigna/reutiliza X-Request-Id y lo propaga a logs y respuestas."""

    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get("x-request-id")
        rid = incoming if incoming and REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        request.state.request_id = rid
        request.state.start_time = time.perf_counter()

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=rid, method=request.method)
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - 500 generico con request_id (nunca stack al cliente)
            log.error("unhandled_exception", exc_info=exc, path=request.url.path)
            response = problem_response(status=500, code="INTERNAL_ERROR", request_id=rid)
            # el 500 nace por fuera de SecurityHeadersMiddleware: se aplican aqui tambien
            _apply_security_headers(response.headers, request.url.path)
        response.headers["X-Request-Id"] = rid
        structlog.contextvars.clear_contextvars()
        return response


class AccessLogMiddleware(BaseHTTPMiddleware):
    """Log JSON de acceso + metricas Prometheus con route plantilla."""

    async def dispatch(self, request: Request, call_next):
        start = getattr(request.state, "start_time", time.perf_counter())
        try:
            response = await call_next(request)
        except Exception:
            duration = max(time.perf_counter() - start, 0.0)
            route = request.scope.get("route")
            route_template = getattr(route, "path", None) or "unmatched"
            http_requests_total.labels(
                method=request.method, route=route_template, status="500",
            ).inc()
            http_request_duration_seconds.labels(
                method=request.method, route=route_template,
            ).observe(duration)
            log.error(
                "http.request",
                method=request.method,
                route=route_template,
                status=500,
                duration_ms=round(duration * 1000, 2),
                user_id=getattr(request.state, "user_id", None),
                tenant_id=getattr(request.state, "tenant_id", None),
                ip=getattr(request.state, "client_ip", None),
            )
            raise
        duration = max(time.perf_counter() - start, 0.0)
        route = request.scope.get("route")
        route_template = getattr(route, "path", None) or "unmatched"
        status = response.status_code

        http_requests_total.labels(
            method=request.method, route=route_template, status=str(status),
        ).inc()
        http_request_duration_seconds.labels(
            method=request.method, route=route_template,
        ).observe(duration)

        log_method = log.error if status >= 500 else log.info
        log_method(
            "http.request",
            method=request.method,
            route=route_template,
            status=status,
            duration_ms=round(duration * 1000, 2),
            user_id=getattr(request.state, "user_id", None),
            tenant_id=getattr(request.state, "tenant_id", None),
            ip=getattr(request.state, "client_ip", None),
        )
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """SEC-HD-01..04: cabeceras de seguridad, no-store en /api y CSP para la SPA."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        _apply_security_headers(response.headers, request.url.path)
        return response


class JsonContentTypeMiddleware(BaseHTTPMiddleware):
    """SEC-IN-09: endpoints con body solo aceptan application/json (415)."""

    METHODS = ("POST", "PUT", "PATCH", "DELETE")
    JSON_TYPE = "application/json"

    async def dispatch(self, request: Request, call_next):
        if request.method in self.METHODS:
            content_length = request.headers.get("content-length")
            transfer_encoding = request.headers.get("transfer-encoding") or ""
            has_body = bool(content_length and content_length.isdigit() and int(content_length) > 0) or (
                "chunked" in transfer_encoding.lower()
            )
            if has_body:
                content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
                if content_type != self.JSON_TYPE:
                    return problem_response(
                        status=415, code="UNSUPPORTED_MEDIA_TYPE", request_id=_rid(request),
                    )
        return await call_next(request)


class _BodyTooLarge(_RequestBodyTooLarge):
    """Se lanza desde receive() mientras FastAPI lee el body.

    FastAPI envuelve cualquier excepcion de lectura en un 400 generico, salvo las
    que reconoce como limite de cuerpo (get_body_limit_error, que desenvuelve los
    ExceptionGroup que anaden los BaseHTTPMiddleware intermedios) y las HTTPException.
    Heredar de la excepcion de Starlette hace que el handler de FastAPI responda 413,
    que nuestro http_exception_handler traduce a PAYLOAD_TOO_LARGE.
    """


class BodySizeLimitMiddleware:
    """SEC-IN-10: body maximo 1 MiB (por Content-Length y conteo en streaming). 413."""

    def __init__(self, app, max_bytes: int = 1024 * 1024) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Marca que FastAPI usa para reconocer el 413 al leer el body (routing.py).
        scope.setdefault(MAX_BODY_SIZE_SCOPE_KEY, self.max_bytes)

        state = scope.get("state") or {}
        request_id = state.get("request_id") if isinstance(state, dict) else None
        headers = Headers(scope=scope)
        content_length = headers.get("content-length")
        if content_length is not None and content_length.isdigit() and int(content_length) > self.max_bytes:
            response = problem_response(
                status=413, code="PAYLOAD_TOO_LARGE", request_id=request_id,
            )
            await response(scope, receive, send)
            return

        received = 0
        response_started = False

        async def wrapped_receive():
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge()
            return message

        async def wrapped_send(message):
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, wrapped_receive, wrapped_send)
        except _BodyTooLarge:
            if not response_started:
                response = problem_response(
                    status=413, code="PAYLOAD_TOO_LARGE", request_id=request_id,
                )
                await response(scope, receive, send)


class TrustedHostGuardMiddleware(BaseHTTPMiddleware):
    """SEC-HD-05: TrustedHostMiddleware con errores problem+json."""

    async def dispatch(self, request: Request, call_next):
        settings = get_settings()
        allowed = settings.app_hosts
        host_header = (request.headers.get("host") or "").strip().lower()
        hostname = host_header
        if hostname.startswith("["):
            hostname = hostname.split("]", 1)[0] + "]"
        elif ":" in hostname:
            hostname = hostname.split(":", 1)[0]
        if "*" not in allowed and hostname not in allowed:
            return problem_response(status=400, code="INVALID_HOST", request_id=_rid(request))
        return await call_next(request)


def _resolve_client_ip(request: Request) -> str:
    settings = get_settings()
    peer = request.client.host if request.client else "unknown"
    forwarded = settings.FORWARDED_ALLOW_IPS
    if forwarded:
        trusted = [item.strip() for item in forwarded.split(",") if item.strip()]
        if "*" in trusted or peer in trusted:
            xff = request.headers.get("x-forwarded-for")
            if xff:
                first = xff.split(",")[0].strip()
                if first:
                    return first[:45]
    return peer


class IPRateLimitMiddleware(BaseHTTPMiddleware):
    """Rate limit por IP para endpoints publicos + rutas sin Authorization (SEC-RL)."""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        method = request.method
        ip = _resolve_client_ip(request)
        request.state.client_ip = ip

        if path.startswith("/health"):
            return await call_next(request)

        rule = self._rule(method, path, has_auth="authorization" in request.headers)
        if rule is None:
            return await call_next(request)

        scope, limit, window = rule
        fail_closed = path.startswith("/api/v1/auth") or path.startswith("/api/v1/invitations")
        try:
            result = ratelimit.check_limit(scope, ip, limit, window)
        except ratelimit.RateLimitBackendDown:
            log.warning("ratelimit.backend_down", scope=scope)
            if fail_closed:
                return problem_response(
                    status=503, code="SERVICE_UNAVAILABLE",
                    headers={"Retry-After": "1"}, request_id=_rid(request),
                )
            return await call_next(request)

        if not result.allowed:
            ratelimit_hits_total.labels(scope=scope).inc()
            log.warning("ratelimit.hit", scope=scope)
            return problem_response(
                status=429, code="RATE_LIMITED", headers=result.headers(),
                meta={"retry_after": result.retry_after}, request_id=_rid(request),
            )
        return await call_next(request)

    @staticmethod
    def _rule(method: str, path: str, *, has_auth: bool) -> tuple[str, int, int] | None:
        if method == "POST" and path == "/api/v1/auth/login":
            return ("login:ip", 20, 60)
        if method == "POST" and path == "/api/v1/auth/register":
            return ("register:ip", 5, 3600)
        if method == "GET" and path == "/api/v1/invitations/preview":
            return ("invitations:public:ip", 10, 60)
        if method == "POST" and path == "/api/v1/invitations/accept":
            return ("invitations:public:ip", 10, 60)
        if method == "POST" and path == "/api/v1/auth/refresh":
            return ("refresh:ip", 30, 60)
        if not has_auth:
            return ("anon:ip", 60, 60)
        return None


class SPAFallbackMiddleware(BaseHTTPMiddleware):
    """Sirve la SPA (React build en backend/static) sin interceptar /api, /health, /metrics."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        if response.status_code != 404 or request.method not in ("GET", "HEAD"):
            return response
        path = request.url.path
        if self._is_reserved(path):
            return response
        if not STATIC_DIR.is_dir():
            return response

        static_root = STATIC_DIR.resolve()
        rel = unquote(path).lstrip("/")
        is_asset = path.startswith("/assets/") or "." in rel.rsplit("/", 1)[-1]
        if rel:
            candidate = (STATIC_DIR / rel).resolve()
            if candidate.is_file() and candidate.is_relative_to(static_root):
                return FileResponse(candidate)
        if is_asset:
            return response  # asset inexistente: no devolver index.html
        index = STATIC_DIR / "index.html"
        if index.is_file():
            return FileResponse(index)
        return response

    @staticmethod
    def _is_reserved(path: str) -> bool:
        for prefix in RESERVED_PREFIXES:
            if path == prefix or path.startswith(prefix + "/"):
                return True
        return False


__all__ = [
    "AccessLogMiddleware",
    "BodySizeLimitMiddleware",
    "IPRateLimitMiddleware",
    "JsonContentTypeMiddleware",
    "RequestContextMiddleware",
    "Response",
    "SPAFallbackMiddleware",
    "SecurityHeadersMiddleware",
    "TrustedHostGuardMiddleware",
]
