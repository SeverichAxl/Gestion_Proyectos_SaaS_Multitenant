"""Endpoints /api/v1/members (Dia 4 sec. 4 - Miembros)."""
from __future__ import annotations

import uuid
from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..core.audit import add_audit
from ..core.auth import AuthContext, deny_access, get_auth_context, require
from ..core.authz import can_manage_member
from ..core.helpers import utcnow
from ..db import get_session
from ..errors import AppError
from ..models import Membership, RefreshToken, User
from ..schemas.common import Page
from ..schemas.members import MemberOut, MemberUpdateIn

router = APIRouter(prefix="/members", tags=["members"])
log = structlog.get_logger("app.members")


def _member_out(membership: Membership, user: User, *, include_email: bool) -> MemberOut:
    return MemberOut(
        user_id=membership.user_id,
        full_name=user.full_name,
        email=user.email if include_email else None,
        role=membership.role,  # type: ignore[arg-type]
        status=membership.status,  # type: ignore[arg-type]
        joined_at=membership.created_at,
    )


@router.get("", response_model=Page[MemberOut], response_model_exclude_none=True)
def list_members(
    status_filter: Annotated[Literal["active", "suspended", "removed"] | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ctx: AuthContext = Depends(require("member:read")),
    session: Session = Depends(get_session),
):
    filters = [Membership.tenant_id == ctx.tenant_id]
    if status_filter is not None:
        filters.append(Membership.status == status_filter)

    total = session.scalar(select(func.count()).select_from(Membership).where(*filters)) or 0
    rows = session.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(*filters)
        .order_by(Membership.created_at.asc(), Membership.id.asc())
        .limit(limit)
        .offset(offset)
    ).all()
    include_email = ctx.can("member:read_email")
    items = [_member_out(m, u, include_email=include_email) for m, u in rows]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def _lock_active_owners(session: Session, tenant_id: uuid.UUID) -> list[uuid.UUID]:
    """SEC-AZ-15: bloquea filas de owners activos para evitar carrera del ultimo owner."""
    return list(
        session.scalars(
            select(Membership.id)
            .where(
                Membership.tenant_id == tenant_id,
                Membership.role == "owner",
                Membership.status == "active",
            )
            .with_for_update()
        ).all()
    )


@router.patch("/{user_id}", response_model=MemberOut, response_model_exclude_none=True)
def update_member(
    user_id: uuid.UUID,
    body: MemberUpdateIn,
    ctx: AuthContext = Depends(require("member:update")),
    session: Session = Depends(get_session),
):
    row = session.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.tenant_id == ctx.tenant_id, Membership.user_id == user_id)
    ).first()
    if row is None:
        raise AppError(404, "NOT_FOUND")
    target, target_user = row
    if target.status == "removed":
        raise AppError(404, "NOT_FOUND")

    new_role = body.role if "role" in body.model_fields_set else None
    new_status = body.status if "status" in body.model_fields_set else None

    # SEC-AZ-12: reglas de gestion de roles (un admin nunca alcanza el chequeo de ultimo owner)
    if not can_manage_member(ctx.role, target.role, new_role):
        deny_access(ctx, "member:update")

    changes: dict = {}
    role_changed = new_role is not None and new_role != target.role
    status_changed = new_status is not None and new_status != target.status

    # SEC-AZ-15: ultimo owner. Se evalua antes de la auto-edicion para que degradar o
    # suspender al ultimo owner devuelva 409 LAST_OWNER (T07); con mas owners, la
    # auto-edicion cae en 403 (SEC-AZ-13, T06).
    reduces_active_owners = (
        target.role == "owner"
        and target.status == "active"
        and ((new_role is not None and new_role != "owner") or (new_status is not None and new_status != "active"))
    )
    if reduces_active_owners:
        owners = _lock_active_owners(session, ctx.tenant_id)
        if len(owners) <= 1:
            raise AppError(409, "LAST_OWNER")

    # SEC-AZ-13: nadie modifica su propio rol/estado
    if target.user_id == ctx.user_id:
        deny_access(ctx, "member:update")

    if role_changed:
        changes["role"] = {"old": target.role, "new": new_role}
        target.role = new_role  # type: ignore[assignment]
    if status_changed:
        changes["status"] = {"old": target.status, "new": new_status}
        target.status = new_status  # type: ignore[assignment]
        if new_status in ("suspended", "removed"):
            session.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.tenant_id == ctx.tenant_id,
                    RefreshToken.user_id == target.user_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=utcnow())
            )

    if changes:
        add_audit(
            session,
            tenant_id=ctx.tenant_id,
            actor_user_id=ctx.user_id,
            entity_type="member",
            entity_id=target.user_id,
            action="role_change",
            changes=changes,
            ip_address=ctx.ip,
        )
    session.commit()

    if role_changed:
        log.info(
            "member.role_changed",
            actor=str(ctx.user_id),
            target=str(target.user_id),
            old=changes["role"]["old"],
            new=changes["role"]["new"],
        )
    return _member_out(target, target_user, include_email=True)


def _member_remove_guard(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    """Permiso base member:remove; el handler aplica la excepcion ABAC de salida propia."""
    return ctx


_member_remove_guard.permission = "member:remove"  # type: ignore[attr-defined]


@router.delete("/{user_id}", status_code=204)
def remove_member(
    user_id: uuid.UUID,
    ctx: AuthContext = Depends(_member_remove_guard),
    session: Session = Depends(get_session),
):
    is_self = user_id == ctx.user_id
    if not is_self and not ctx.can("member:remove"):
        deny_access(ctx, "member:remove")

    row = session.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.tenant_id == ctx.tenant_id, Membership.user_id == user_id)
    ).first()
    if row is None:
        raise AppError(404, "NOT_FOUND")
    target, _target_user = row
    if target.status == "removed":
        raise AppError(404, "NOT_FOUND")

    if not is_self:
        # SEC-AZ-12: admin solo gestiona member/viewer; owner gestiona a cualquiera
        if not can_manage_member(ctx.role, target.role, None):
            deny_access(ctx, "member:remove")

    # SEC-AZ-13 / SEC-AZ-15: salir uno mismo se permite salvo si es el ultimo owner
    if target.role == "owner" and target.status == "active":
        owners = _lock_active_owners(session, ctx.tenant_id)
        if len(owners) <= 1:
            raise AppError(409, "LAST_OWNER")

    old_status = target.status
    target.status = "removed"
    session.execute(
        update(RefreshToken)
        .where(
            RefreshToken.tenant_id == ctx.tenant_id,
            RefreshToken.user_id == target.user_id,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=utcnow())
    )
    add_audit(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        entity_type="member",
        entity_id=target.user_id,
        action="role_change",
        changes={"status": {"old": old_status, "new": "removed"}},
        ip_address=ctx.ip,
    )
    session.commit()
    return Response(status_code=204)
