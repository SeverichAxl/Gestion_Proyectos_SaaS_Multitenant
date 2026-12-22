"""Endpoints /api/v1/tenant (Dia 4 sec. 4 - Tenant)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy import update
from sqlalchemy.orm import Session

from ..core.audit import add_audit
from ..core.auth import AuthContext, require
from ..core.helpers import client_ip, utcnow
from ..db import get_session
from ..errors import AppError
from ..models import RefreshToken, Tenant
from ..schemas.tenant import DeleteTenantIn, TenantOut, TenantUpdateIn

router = APIRouter(prefix="/tenant", tags=["tenant"])


def _tenant_out(tenant: Tenant) -> TenantOut:
    return TenantOut(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        plan=tenant.plan,
        status=tenant.status,
        created_at=tenant.created_at,
    )


@router.get("", response_model=TenantOut)
def get_tenant(
    ctx: AuthContext = Depends(require("tenant:read")),
    session: Session = Depends(get_session),
):
    tenant = session.get(Tenant, ctx.tenant_id)
    if tenant is None:
        raise AppError(404, "NOT_FOUND")
    return _tenant_out(tenant)


@router.patch("", response_model=TenantOut)
def update_tenant(
    body: TenantUpdateIn,
    ctx: AuthContext = Depends(require("tenant:update")),
    session: Session = Depends(get_session),
):
    tenant = session.get(Tenant, ctx.tenant_id)
    if tenant is None or tenant.deleted_at is not None:
        raise AppError(404, "NOT_FOUND")
    changes: dict = {}
    if body.name != tenant.name:
        changes["name"] = {"old": tenant.name, "new": body.name}
        tenant.name = body.name
    if changes:
        add_audit(
            session,
            tenant_id=ctx.tenant_id,
            actor_user_id=ctx.user_id,
            entity_type="tenant",
            entity_id=ctx.tenant_id,
            action="update",
            changes=changes,
            ip_address=ctx.ip,
        )
    session.commit()
    return _tenant_out(tenant)


@router.delete("", status_code=204)
def delete_tenant(
    body: DeleteTenantIn,
    ctx: AuthContext = Depends(require("tenant:delete")),
    session: Session = Depends(get_session),
):
    tenant = session.get(Tenant, ctx.tenant_id)
    if tenant is None or tenant.deleted_at is not None:
        raise AppError(404, "NOT_FOUND")
    if body.confirm_slug != tenant.slug:
        raise AppError(422, "CONFIRMATION_MISMATCH", "El slug de confirmación no coincide.")

    old_status = tenant.status
    tenant.status = "closed"
    tenant.deleted_at = utcnow()
    # Revocar todas las sesiones del tenant (RLS permite el UPDATE dentro del tenant)
    session.execute(
        update(RefreshToken)
        .where(RefreshToken.tenant_id == ctx.tenant_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    add_audit(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        entity_type="tenant",
        entity_id=ctx.tenant_id,
        action="delete",
        changes={"status": {"old": old_status, "new": "closed"}},
        ip_address=client_ip(ctx.request),
    )
    session.commit()
    return Response(status_code=204)
