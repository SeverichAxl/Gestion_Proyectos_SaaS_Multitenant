"""Endpoints /api/v1/invitations (Dia 4 sec. 4 - Invitaciones)."""
from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.audit import add_audit
from ..core.auth import AuthContext, deny_access, public_access, require
from ..core.authz import can_invite_with_role
from ..core.cookies import set_refresh_cookie
from ..core.db_functions import auth_accept_invitation, auth_preview_invitation
from ..core.helpers import client_ip, normalize_email, utcnow
from ..core.sessions import issue_session
from ..db import get_session, set_tenant
from ..email import EmailSender, build_email_sender, send_invitation_task
from ..errors import AppError
from ..metrics import auth_login_total
from ..models import Invitation, Membership, Tenant, User
from ..ratelimit import enforce
from ..schemas.auth import AuthSuccessOut
from ..schemas.common import Page
from ..schemas.invitations import (
    InvitationAcceptIn,
    InvitationCreateIn,
    InvitationOut,
    InvitationPreviewOut,
)
from ..security import (
    generate_opaque_token,
    hash_password,
    sha256_hex,
    validate_password_strength,
    verify_password,
)

router = APIRouter(prefix="/invitations", tags=["invitations"])
log = structlog.get_logger("app.invitations")
_settings = get_settings()

# Interfaz EmailSender (Console en dev, SMTP en prod). Los tests pueden sustituirla.
email_sender: EmailSender = build_email_sender()

# dev_accept_url solo se expone en ENV=dev (Dia 4 sec. 3 - Invitation)
_EXCLUDE_DEV = None if _settings.ENV == "dev" else {"dev_accept_url"}


def _invitation_out(inv: Invitation, dev_accept_url: str | None = None) -> InvitationOut:
    return InvitationOut(
        id=inv.id,
        email=inv.email,
        role=inv.role,
        invited_by=inv.invited_by,
        expires_at=inv.expires_at,
        created_at=inv.created_at,
        dev_accept_url=dev_accept_url,
    )


def _accept_url(token: str) -> str:
    # SEC-IN-11: siempre con APP_ORIGIN de configuracion, nunca con Host/Origin de la peticion
    return f"{_settings.APP_ORIGIN.rstrip('/')}/invitations/accept?token={token}"


def _schedule_invitation_email(
    background_tasks: BackgroundTasks, *, to: str, accept_url: str, tenant_name: str,
) -> None:
    background_tasks.add_task(
        send_invitation_task, email_sender, to=to, accept_url=accept_url, tenant_name=tenant_name,
    )


@router.post(
    "", status_code=201, response_model=InvitationOut,
    response_model_exclude=_EXCLUDE_DEV,
)
def create_invitation(
    body: InvitationCreateIn,
    response: Response,
    background_tasks: BackgroundTasks,
    ctx: AuthContext = Depends(require("member:invite")),
    session: Session = Depends(get_session),
):
    enforce("invitations:user", str(ctx.user_id), 20, 3600, fail_closed=False)
    enforce("invitations:tenant", str(ctx.tenant_id), 100, 86400, fail_closed=False)

    # SEC-AZ-12: admin no puede invitar con rol admin
    if not can_invite_with_role(ctx.role, body.role):
        deny_access(ctx, "member:invite")

    email = normalize_email(str(body.email))

    existing_member = session.execute(
        select(Membership.id)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.tenant_id == ctx.tenant_id,
            func.lower(User.email) == email,
            Membership.status != "removed",
        )
    ).first()
    if existing_member is not None:
        raise AppError(409, "ALREADY_MEMBER")

    pending = session.scalar(
        select(Invitation.id).where(
            Invitation.tenant_id == ctx.tenant_id,
            func.lower(Invitation.email) == email,
            Invitation.accepted_at.is_(None),
        )
    )
    if pending is not None:
        raise AppError(409, "INVITATION_ALREADY_PENDING")

    raw_token = generate_opaque_token()
    invitation = Invitation(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        email=email,
        role=body.role,
        token_hash=sha256_hex(raw_token),
        invited_by=ctx.user_id,
        expires_at=utcnow() + timedelta(hours=_settings.INVITATION_TTL_HOURS),
    )
    session.add(invitation)
    session.flush()
    add_audit(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        entity_type="invitation",
        entity_id=invitation.id,
        action="invite",
        changes={"role": {"old": None, "new": body.role}},
        ip_address=client_ip(ctx.request),
    )
    # El email se envia DESPUES del commit (BackgroundTasks)
    session.commit()
    accept_url = _accept_url(raw_token)
    _schedule_invitation_email(
        background_tasks, to=email, accept_url=accept_url, tenant_name=ctx.tenant_name,
    )
    response.headers["Location"] = f"/api/v1/invitations/{invitation.id}"
    return _invitation_out(invitation, accept_url)


# En un Page[T] el exclude de Pydantic es anidado: nunca exponer dev_accept_url en el listado.
_EXCLUDE_DEV_LIST = {"items": {"__all__": {"dev_accept_url"}}}


@router.get(
    "", response_model=Page[InvitationOut],
    response_model_exclude=_EXCLUDE_DEV_LIST,
)
def list_invitations(
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ctx: AuthContext = Depends(require("invitation:read")),
    session: Session = Depends(get_session),
):
    filters = [Invitation.tenant_id == ctx.tenant_id, Invitation.accepted_at.is_(None)]
    total = session.scalar(select(func.count()).select_from(Invitation).where(*filters)) or 0
    rows = session.scalars(
        select(Invitation)
        .where(*filters)
        .order_by(Invitation.created_at.desc(), Invitation.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "items": [_invitation_out(inv) for inv in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get(
    "/preview", response_model=InvitationPreviewOut,
    dependencies=[Depends(public_access)],
)
def preview_invitation(
    token: Annotated[str, Query(min_length=1, max_length=512)],
    session: Session = Depends(get_session),
):
    preview = auth_preview_invitation(session, sha256_hex(token))
    if preview is None:
        raise AppError(404, "INVITATION_INVALID")
    return {
        "tenant_name": preview["tenant_name"],
        "email": preview["invited_email"],
        "role": preview["invited_role"],
        "expires_at": preview["expires_at"],
        "user_exists": preview["user_exists"],
    }


@router.post(
    "/accept", response_model=AuthSuccessOut,
    dependencies=[Depends(public_access)],
)
def accept_invitation(
    body: InvitationAcceptIn,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    token_hash = sha256_hex(body.token)
    preview = auth_preview_invitation(session, token_hash)
    if preview is None:
        raise AppError(404, "INVITATION_INVALID")

    email = normalize_email(str(preview["invited_email"]))
    user = session.scalar(select(User).where(func.lower(User.email) == email))

    if user is not None:
        # Usuario existente: poseer el token + conocer su password es la prueba de identidad
        if not user.is_active or not verify_password(user.password_hash, body.password):
            auth_login_total.labels(result="failure").inc()
            log.warning("auth.login.failure", user_id=str(user.id), reason="bad_password", ip=None)
            raise AppError(401, "INVALID_CREDENTIALS", "Correo o contraseña incorrectos.")
    else:
        if not body.full_name:
            raise AppError(
                422, "VALIDATION_ERROR",
                errors=[{
                    "field": "full_name",
                    "code": "missing",
                    "message": "El nombre es obligatorio para crear la cuenta.",
                }],
            )
        validate_password_strength(body.password)
        user = User(
            id=uuid.uuid4(),
            email=email,
            password_hash=hash_password(body.password),
            full_name=body.full_name,
        )
        session.add(user)
        session.flush()  # posible EMAIL_TAKEN por carrera -> 409

    accepted = auth_accept_invitation(session, token_hash, user.id)
    if accepted is None:
        raise AppError(404, "INVITATION_INVALID")
    tenant_id: uuid.UUID = accepted["tenant_id"]
    role: str = accepted["role"]

    set_tenant(session, tenant_id)
    tenant = session.get(Tenant, tenant_id)
    if tenant is None or tenant.status != "active" or tenant.deleted_at is not None:
        raise AppError(404, "INVITATION_INVALID")

    invitation = session.scalar(
        select(Invitation).where(Invitation.token_hash == token_hash, Invitation.tenant_id == tenant_id)
    )
    invitation_id = invitation.id if invitation is not None else user.id
    add_audit(
        session,
        tenant_id=tenant_id,
        actor_user_id=user.id,
        entity_type="invitation",
        entity_id=invitation_id,
        action="invite",
        changes={"accepted_by": {"old": None, "new": str(user.id)}},
        ip_address=client_ip(request),
    )
    payload, raw_token = issue_session(
        session,
        user=user,
        tenant_id=tenant_id,
        tenant_name=tenant.name,
        tenant_slug=tenant.slug,
        role=role,
        ip=client_ip(request),
        audit_login=True,
    )
    session.commit()
    log.info("invitation.accepted", actor=str(user.id), tenant_id=str(tenant_id), invitation_id=str(invitation_id))
    set_refresh_cookie(response, raw_token)
    return payload


@router.delete("/{invitation_id}", status_code=204)
def revoke_invitation(
    invitation_id: uuid.UUID,
    ctx: AuthContext = Depends(require("invitation:revoke")),
    session: Session = Depends(get_session),
):
    invitation = session.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.tenant_id == ctx.tenant_id,
            Invitation.accepted_at.is_(None),
        )
    )
    if invitation is None:
        raise AppError(404, "NOT_FOUND")
    entity_id = invitation.id
    session.delete(invitation)
    session.flush()
    add_audit(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        entity_type="invitation",
        entity_id=entity_id,
        action="invite",
        changes={"revoked": {"old": False, "new": True}},
        ip_address=ctx.ip,
    )
    session.commit()
    return Response(status_code=204)


@router.post(
    "/{invitation_id}/resend", response_model=InvitationOut,
    response_model_exclude=_EXCLUDE_DEV,
)
def resend_invitation(
    invitation_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    ctx: AuthContext = Depends(require("member:invite")),
    session: Session = Depends(get_session),
):
    enforce("invitations:user", str(ctx.user_id), 20, 3600, fail_closed=False)
    enforce("invitations:tenant", str(ctx.tenant_id), 100, 86400, fail_closed=False)

    invitation = session.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.tenant_id == ctx.tenant_id,
            Invitation.accepted_at.is_(None),
        )
    )
    if invitation is None:
        raise AppError(404, "NOT_FOUND")
    if ctx.role == "admin" and invitation.role == "admin":
        deny_access(ctx, "member:invite")

    raw_token = generate_opaque_token()
    old_expires = invitation.expires_at
    invitation.token_hash = sha256_hex(raw_token)
    invitation.expires_at = utcnow() + timedelta(hours=_settings.INVITATION_TTL_HOURS)
    add_audit(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        entity_type="invitation",
        entity_id=invitation.id,
        action="invite",
        changes={"expires_at": {"old": old_expires.isoformat(), "new": invitation.expires_at.isoformat()}},
        ip_address=ctx.ip,
    )
    session.commit()
    accept_url = _accept_url(raw_token)
    _schedule_invitation_email(
        background_tasks, to=invitation.email, accept_url=accept_url, tenant_name=ctx.tenant_name,
    )
    return _invitation_out(invitation, accept_url)
