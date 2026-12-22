"""Aplicacion FastAPI: una imagen (API + SPA), mismo origen, sin CORS (ADR-015/024)."""
from __future__ import annotations

from fastapi import FastAPI

from .config import get_settings
from .errors import register_error_handlers
from .logging_setup import configure_logging
from .middleware import (
    AccessLogMiddleware,
    BodySizeLimitMiddleware,
    IPRateLimitMiddleware,
    JsonContentTypeMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
    SPAFallbackMiddleware,
    TrustedHostGuardMiddleware,
)
from .routers import audit, auth, health, invitations, members, projects, tasks, tenant

API_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()

    app = FastAPI(
        title="SaaS B2B Multi-tenant · Gestión de proyectos",
        version="1.0.0",
        description="API REST/JSON multi-tenant con RLS, RBAC+ABAC y problemas RFC 9457.",
        docs_url="/docs" if settings.DOCS_ENABLED else None,
        redoc_url="/redoc" if settings.DOCS_ENABLED else None,
        openapi_url="/openapi.json" if settings.DOCS_ENABLED else None,
    )
    app.state.settings = settings

    register_error_handlers(app)

    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(tenant.router, prefix=API_PREFIX)
    app.include_router(members.router, prefix=API_PREFIX)
    app.include_router(invitations.router, prefix=API_PREFIX)
    app.include_router(projects.router, prefix=API_PREFIX)
    app.include_router(tasks.router, prefix=API_PREFIX)
    app.include_router(audit.router, prefix=API_PREFIX)
    app.include_router(health.router)

    # El ultimo en agregarse es el mas externo (Dia 4 sec. 7.1)
    app.add_middleware(SPAFallbackMiddleware)
    app.add_middleware(IPRateLimitMiddleware)
    app.add_middleware(TrustedHostGuardMiddleware)
    app.add_middleware(JsonContentTypeMiddleware)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.MAX_BODY_BYTES)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestContextMiddleware)

    return app


app = create_app()
