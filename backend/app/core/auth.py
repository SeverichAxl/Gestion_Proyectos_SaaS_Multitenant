"""Dependencias de autenticacion y autorizacion (mediacion completa, SEC-AZ-20)."""
from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass

import structlog
from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_session, set_tenant
from ..errors import AppError
from ..metrics import authz_denied_total
from ..models import User
from ..ratelimit import enforce
from ..security import (
    decode_token,
    extract_bearer_token,
    parse_uuid_claim,
)
from .authz import PERMISSIONS, Principal, Role, has_permission
from .helpers import client_ip

log = structlog.get_logger("app.auth")


@dataclass
class AuthContext:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: Role
    email: str
    full_name: str
    tenant_name: str
    tenant_slug: str
    ip: str | None
    request: Request

    @property
    def principal(self) -> Principal:
        return Principal(user_id=self.user_id, role=self.role)

    def can(self, permission: str) -> bool:
        return has_permission(self.role, permission)


def route_template(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if path else request.url.path


def get_auth_context(
    request: Request,
    session: Session = Depends(get_session),
) -> AuthContext:
    """Valida JWT -> abre transaccion -> set_config -> membership + tenant activos en BD."""
    token = extract_bearer_token(request.headers.get("authorization"))
    payload = decode_token(token, "access")
    user_id = parse_uuid_claim(payload, "sub")
    tenant_id = parse_uuid_claim(payload, "tid")

    request.state.user_id = str(user_id)
    request.state.tenant_id = str(tenant_id)
    structlog.contextvars.bind_contextvars(user_id=str(user_id), tenant_id=str(tenant_id))

    # SEC-AZ-03: set_config antes de cualquier consulta de negocio
    set_tenant(session, tenant_id)

    row = session.execute(
        text(
            """
            SELECT m.role                AS membership_role,
                   m.status              AS membership_status,
                   t.name                AS tenant_name,
                   t.slug                AS tenant_slug,
                   t.status              AS tenant_status,
                   t.deleted_at          AS tenant_deleted_at,
                   u.email               AS email,
                   u.full_name           AS full_name,
                   u.is_active           AS user_active
            FROM memberships m
            JOIN tenants t ON t.id = m.tenant_id
            JOIN users u ON u.id = m.user_id
            WHERE m.tenant_id = :tid AND m.user_id = :uid
            """
        ),
        {"tid": tenant_id, "uid": user_id},
    ).mappings().first()

    if row is None or not row["user_active"] or row["membership_status"] != "active":
        raise AppError(401, "UNAUTHENTICATED", "Tu sesión ya no es válida. Inicia sesión de nuevo.")
    if row["tenant_status"] != "active" or row["tenant_deleted_at"] is not None:
        raise AppError(403, "TENANT_INACTIVE")

    # Rate limit autenticado (fail-open con alerta si Redis cae)
    enforce("api:user", str(user_id), 120, 60, fail_closed=False)
    enforce("api:tenant", str(tenant_id), 600, 60, fail_closed=False)
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        enforce("write:user", str(user_id), 60, 60, fail_closed=False)

    return AuthContext(
        user_id=user_id,
        tenant_id=tenant_id,
        role=Role(str(row["membership_role"])),
        email=str(row["email"]),
        full_name=str(row["full_name"]),
        tenant_name=str(row["tenant_name"]),
        tenant_slug=str(row["tenant_slug"]),
        ip=client_ip(request),
        request=request,
    )


def deny_access(ctx: AuthContext, permission: str) -> None:
    """Registra authz.denied y lanza 403 FORBIDDEN (para reglas ABAC)."""
    authz_denied_total.labels(permission=permission).inc()
    log.warning(
        "authz.denied",
        permission=permission,
        role=str(ctx.role),
        route=route_template(ctx.request),
    )
    raise AppError(403, "FORBIDDEN")


def require(permission: str):
    """Dependencia FastAPI: RBAC por mapa unico. Deny-by-default."""
    if permission not in PERMISSIONS:
        raise RuntimeError(f"Permiso no declarado en PERMISSIONS: {permission}")

    def dependency(
        request: Request,
        ctx: AuthContext = Depends(get_auth_context),
    ) -> AuthContext:
        if not has_permission(ctx.role, permission):
            deny_access(ctx, permission)
        return ctx

    dependency.permission = permission  # type: ignore[attr-defined]
    return dependency


def public_access() -> None:
    """Dependencia marcadora para rutas publicas explicitas (SEC-AZ-21)."""
    return None


public_access.is_public = True  # type: ignore[attr-defined]


def get_selection_user(
    request: Request,
    session: Session = Depends(get_session),
) -> User:
    """Valida un selection token (typ=select_tenant) y devuelve el usuario activo."""
    token = extract_bearer_token(request.headers.get("authorization"))
    payload = decode_token(token, "select_tenant")
    user_id = parse_uuid_claim(payload, "sub")
    user = session.get(User, user_id)
    if user is None or not user.is_active:
        raise AppError(401, "UNAUTHENTICATED")
    request.state.user_id = str(user_id)
    structlog.contextvars.bind_contextvars(user_id=str(user_id))
    return user


get_selection_user.selection_token = True  # type: ignore[attr-defined]
get_auth_context.authenticated_only = True  # type: ignore[attr-defined]


def verify_metrics_token(request: Request) -> None:
    """Protege /metrics con Authorization: Bearer ${METRICS_TOKEN}."""
    settings = get_settings()
    auth = request.headers.get("authorization") or ""
    token = auth[7:].strip() if auth.startswith("Bearer ") else ""
    if not settings.METRICS_TOKEN or not token or not secrets.compare_digest(token, settings.METRICS_TOKEN):
        raise AppError(401, "UNAUTHENTICATED", "Token de métricas inválido.")


verify_metrics_token.self_authenticated = True  # type: ignore[attr-defined]
