"""Endpoints /api/v1/auth/* (Dia 4 sec. 4 - Auth)."""
from __future__ import annotations

import uuid

import structlog
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.audit import add_audit
from ..core.auth import AuthContext, get_auth_context, get_selection_user, public_access
from ..core.authz import permissions_for
from ..core.cookies import check_csrf, clear_refresh_cookie, set_refresh_cookie
from ..core.db_functions import (
    auth_inspect_refresh_token,
    auth_list_memberships,
    auth_revoke_all_user_tokens,
    auth_revoke_refresh_family,
    auth_rotate_refresh_token,
)
from ..core.helpers import client_ip, generate_unique_slug, normalize_email, utcnow
from ..core.sessions import issue_session, refresh_expiry
from ..db import get_session, set_tenant
from ..errors import AppError, constraint_of, sqlstate_of
from ..metrics import auth_login_total, auth_refresh_reuse_total
from ..models import Membership, Tenant, User
from ..ratelimit import (
    clear_login_failures,
    enforce,
    login_lock_ttl,
    rate_limited_error,
    record_login_failure,
)
from ..schemas.auth import (
    AuthSuccessOut,
    ChangePasswordIn,
    LoginIn,
    MeOut,
    RegisterIn,
    SelectTenantIn,
    SwitchTenantIn,
    TenantSelectionOut,
)
from ..security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    create_selection_token,
    generate_opaque_token,
    hash_password,
    needs_rehash,
    sha256_hex,
    validate_password_strength,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])
log = structlog.get_logger("app.auth")


def _tenants_payload(memberships: list[dict]) -> list[dict]:
    return [
        {"id": m["tenant_id"], "name": m["tenant_name"], "slug": m["tenant_slug"], "role": m["role"]}
        for m in memberships
    ]


@router.post(
    "/register", status_code=201, response_model=AuthSuccessOut,
    dependencies=[Depends(public_access)],
)
def register(
    body: RegisterIn,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    email = normalize_email(str(body.email))
    validate_password_strength(body.password)

    tenant_id = uuid.uuid4()
    tenant: Tenant | None = None
    for attempt in range(5):
        candidate = generate_unique_slug(session, body.tenant_name, randomize=attempt > 0)
        try:
            with session.begin_nested():
                tenant = Tenant(id=tenant_id, name=body.tenant_name, slug=candidate)
                session.add(tenant)
                session.flush()
            break
        except IntegrityError as exc:
            tenant = None
            if constraint_of(exc) == "tenants_slug_uq" and sqlstate_of(exc) == "23505" and attempt < 4:
                continue
            raise
    if tenant is None:
        raise AppError(503, "SERVICE_UNAVAILABLE", headers={"Retry-After": "1"})

    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(body.password),
        full_name=body.full_name,
    )
    session.add(user)
    session.flush()  # users_email_lower_uq -> 409 EMAIL_TAKEN (rollback incluye tenant)

    set_tenant(session, tenant_id)
    session.add(Membership(tenant_id=tenant_id, user_id=user.id, role="owner", status="active"))
    session.flush()
    add_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=user.id,
        entity_type="tenant",
        entity_id=tenant_id,
        action="create",
        changes={"name": {"old": None, "new": tenant.name}, "slug": {"old": None, "new": tenant.slug}},
        ip_address=client_ip(request),
    )
    payload, raw_token = issue_session(
        session,
        user=user,
        tenant_id=tenant_id,
        tenant_name=tenant.name,
        tenant_slug=tenant.slug,
        role="owner",
        ip=client_ip(request),
        audit_login=False,
    )
    session.commit()
    set_refresh_cookie(response, raw_token)
    log.info("auth.register.success", user_id=str(user.id), tenant_id=str(tenant_id))
    return payload


@router.post(
    "/login", response_model=AuthSuccessOut | TenantSelectionOut,
    dependencies=[Depends(public_access)],
)
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    email = normalize_email(str(body.email))
    email_hash = sha256_hex(email)
    ip = client_ip(request)

    # Rate limit por email (5/min) y lockout (10 fallos/15 min -> 15 min)
    enforce("login:email", email_hash, 5, 60, fail_closed=True)
    lock_ttl = login_lock_ttl(email_hash)
    if lock_ttl > 0:
        auth_login_total.labels(result="locked").inc()
        log.warning("auth.login.failure", reason="locked", ip=ip)
        raise rate_limited_error("login:lockout", retry_after=lock_ttl, limit=10)

    user = session.scalar(select(User).where(func.lower(User.email) == email))
    if user is None:
        verify_password(DUMMY_PASSWORD_HASH, body.password)  # tiempo constante (SEC-AU-04)
        record_login_failure(email_hash)
        auth_login_total.labels(result="failure").inc()
        log.warning("auth.login.failure", reason="unknown_user", ip=ip)
        raise AppError(401, "INVALID_CREDENTIALS", "Correo o contraseña incorrectos.")

    if not verify_password(user.password_hash, body.password):
        record_login_failure(email_hash)
        auth_login_total.labels(result="failure").inc()
        log.warning("auth.login.failure", user_id=str(user.id), reason="bad_password", ip=ip)
        raise AppError(401, "INVALID_CREDENTIALS", "Correo o contraseña incorrectos.")

    if not user.is_active:
        record_login_failure(email_hash)
        auth_login_total.labels(result="failure").inc()
        log.warning("auth.login.failure", user_id=str(user.id), reason="inactive_user", ip=ip)
        raise AppError(401, "INVALID_CREDENTIALS", "Correo o contraseña incorrectos.")

    clear_login_failures(email_hash)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    user.last_login_at = utcnow()
    auth_login_total.labels(result="success").inc()
    log.info("auth.login.success", user_id=str(user.id), ip=ip)

    memberships = auth_list_memberships(session, user.id)
    if not memberships:
        session.commit()
        raise AppError(403, "NO_ACTIVE_MEMBERSHIP")
    if len(memberships) > 1:
        selection_token = create_selection_token(user.id)
        session.commit()
        return TenantSelectionOut(
            selection_token=selection_token,
            expires_in=300,
            tenants=_tenants_payload(memberships),
        )

    m = memberships[0]
    tenant_id = m["tenant_id"]
    set_tenant(session, tenant_id)
    payload, raw_token = issue_session(
        session,
        user=user,
        tenant_id=tenant_id,
        tenant_name=m["tenant_name"],
        tenant_slug=m["tenant_slug"],
        role=m["role"],
        ip=ip,
        audit_login=True,
    )
    session.commit()
    set_refresh_cookie(response, raw_token)
    return payload


@router.post("/select-tenant", response_model=AuthSuccessOut)
def select_tenant(
    body: SelectTenantIn,
    request: Request,
    response: Response,
    user: User = Depends(get_selection_user),
    session: Session = Depends(get_session),
):
    enforce("select-tenant:user", str(user.id), 10, 60, fail_closed=True)

    memberships = auth_list_memberships(session, user.id)
    chosen = next((m for m in memberships if m["tenant_id"] == body.tenant_id), None)
    if chosen is None:
        raise AppError(403, "FORBIDDEN", "No perteneces a ese espacio de trabajo.")

    set_tenant(session, chosen["tenant_id"])
    payload, raw_token = issue_session(
        session,
        user=user,
        tenant_id=chosen["tenant_id"],
        tenant_name=chosen["tenant_name"],
        tenant_slug=chosen["tenant_slug"],
        role=chosen["role"],
        ip=client_ip(request),
        audit_login=True,
    )
    session.commit()
    set_refresh_cookie(response, raw_token)
    return payload


@router.post("/switch-tenant", response_model=AuthSuccessOut)
def switch_tenant(
    body: SwitchTenantIn,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
):
    enforce("switch-tenant:user", str(ctx.user_id), 10, 60, fail_closed=True)

    memberships = auth_list_memberships(session, ctx.user_id)
    chosen = next((m for m in memberships if m["tenant_id"] == body.tenant_id), None)
    if chosen is None:
        raise AppError(403, "FORBIDDEN", "No perteneces a ese espacio de trabajo.")

    # Revocar la familia de refresh anterior (cookie actual)
    old_raw = request.cookies.get(get_settings().REFRESH_COOKIE_NAME)
    if old_raw:
        auth_revoke_refresh_family(session, sha256_hex(old_raw))

    user = session.get(User, ctx.user_id)
    if user is None or not user.is_active:
        raise AppError(401, "UNAUTHENTICATED")

    set_tenant(session, chosen["tenant_id"])
    payload, raw_token = issue_session(
        session,
        user=user,
        tenant_id=chosen["tenant_id"],
        tenant_name=chosen["tenant_name"],
        tenant_slug=chosen["tenant_slug"],
        role=chosen["role"],
        ip=ctx.ip,
        audit_login=True,
    )
    session.commit()
    set_refresh_cookie(response, raw_token)
    log.info("auth.tenant.switch", user_id=str(ctx.user_id), tenant_id=str(chosen["tenant_id"]))
    return payload


@router.post(
    "/refresh", response_model=AuthSuccessOut,
    dependencies=[Depends(public_access)],
)
def refresh(
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    check_csrf(request)
    settings = get_settings()
    raw_token = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if not raw_token:
        raise AppError(401, "REFRESH_INVALID", clear_cookie=True)

    old_hash = sha256_hex(raw_token)
    info = auth_inspect_refresh_token(session, old_hash)
    if info is None:
        raise AppError(401, "REFRESH_INVALID", clear_cookie=True)

    # Reutilizacion de un token ya rotado/revocado: revocar toda la familia y alertar
    if info["revoked_at"] is not None:
        auth_rotate_refresh_token(
            session, old_hash, sha256_hex(generate_opaque_token()), refresh_expiry(),
        )
        session.commit()
        auth_refresh_reuse_total.inc()
        log.error(
            "auth.refresh.reuse_detected",
            user_id=str(info["user_id"]),
            tenant_id=str(info["tenant_id"]),
            family_id=str(info["family_id"]),
        )
        raise AppError(401, "REFRESH_INVALID", clear_cookie=True)

    new_raw = generate_opaque_token()
    rotated = auth_rotate_refresh_token(
        session, old_hash, sha256_hex(new_raw), refresh_expiry(),
    )
    if rotated is None:
        # Token expirado o membership ya no activo: la funcion pudo insertar un token
        # nuevo antes de comprobar el membership, asi que revocamos la familia completa.
        auth_revoke_refresh_family(session, old_hash)
        session.commit()
        raise AppError(401, "REFRESH_INVALID", clear_cookie=True)

    user_id: uuid.UUID = rotated["user_id"]
    tenant_id: uuid.UUID = rotated["tenant_id"]
    role: str = rotated["role"]

    user = session.get(User, user_id)
    tenant = session.get(Tenant, tenant_id)
    if user is None or not user.is_active:
        auth_revoke_refresh_family(session, old_hash)
        session.commit()
        raise AppError(401, "REFRESH_INVALID", clear_cookie=True)
    if tenant is None or tenant.status != "active" or tenant.deleted_at is not None:
        auth_revoke_refresh_family(session, old_hash)
        session.commit()
        raise AppError(403, "TENANT_INACTIVE", clear_cookie=True)

    session.commit()
    set_refresh_cookie(response, new_raw)
    return {
        "status": "authenticated",
        "access_token": create_access_token(user.id, tenant_id),
        "token_type": "Bearer",
        "expires_in": settings.ACCESS_TTL_MIN * 60,
        "user": {"id": user.id, "email": user.email, "full_name": user.full_name},
        "tenant": {"id": tenant.id, "name": tenant.name, "slug": tenant.slug},
        "role": role,
    }


@router.post("/logout", status_code=204, dependencies=[Depends(public_access)])
def logout(request: Request, session: Session = Depends(get_session)):
    check_csrf(request)
    settings = get_settings()
    raw_token = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if raw_token:
        old_hash = sha256_hex(raw_token)
        info = auth_inspect_refresh_token(session, old_hash)
        auth_revoke_refresh_family(session, old_hash)
        session.commit()
        log.info(
            "auth.logout",
            user_id=str(info["user_id"]) if info else None,
            tenant_id=str(info["tenant_id"]) if info else None,
        )
    resp = Response(status_code=204)
    clear_refresh_cookie(resp)
    return resp


@router.get("/me", response_model=MeOut)
def me(ctx: AuthContext = Depends(get_auth_context)):
    return {
        "user": {"id": ctx.user_id, "email": ctx.email, "full_name": ctx.full_name},
        "tenant": {"id": ctx.tenant_id, "name": ctx.tenant_name, "slug": ctx.tenant_slug},
        "role": str(ctx.role),
        "permissions": permissions_for(ctx.role),
    }


@router.post("/change-password", response_model=AuthSuccessOut)
def change_password(
    body: ChangePasswordIn,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
):
    enforce("change-password:user", str(ctx.user_id), 10, 60, fail_closed=True)
    user = session.get(User, ctx.user_id)
    if user is None or not verify_password(user.password_hash, body.current_password):
        log.warning("auth.password.change_failed", user_id=str(ctx.user_id))
        raise AppError(401, "INVALID_CREDENTIALS", "La contraseña actual no es correcta.")

    validate_password_strength(body.new_password)
    user.password_hash = hash_password(body.new_password)
    auth_revoke_all_user_tokens(session, ctx.user_id)

    set_tenant(session, ctx.tenant_id)
    payload, raw_token = issue_session(
        session,
        user=user,
        tenant_id=ctx.tenant_id,
        tenant_name=ctx.tenant_name,
        tenant_slug=ctx.tenant_slug,
        role=str(ctx.role),
        ip=ctx.ip,
        audit_login=False,
    )
    session.commit()
    set_refresh_cookie(response, raw_token)
    log.info("auth.password.changed", user_id=str(ctx.user_id), tenant_id=str(ctx.tenant_id))
    return payload


# Nota: se importa aqui para evitar ciclo con update/refresh (no usado en otras ramas)
__all__ = ["router"]
