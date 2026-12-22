"""Emision de sesiones: access JWT en memoria + refresh opaco en cookie."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import RefreshToken, User, utcnow
from ..security import create_access_token, generate_opaque_token, sha256_hex
from .audit import add_audit


def refresh_expiry():
    return utcnow() + timedelta(days=get_settings().REFRESH_TTL_DAYS)


def issue_session(
    session: Session,
    *,
    user: User,
    tenant_id: uuid.UUID,
    tenant_name: str,
    tenant_slug: str,
    role: str,
    ip: str | None = None,
    audit_login: bool = True,
    actor_user_id: uuid.UUID | None = None,
) -> tuple[dict, str]:
    """Crea un refresh token (familia nueva) y devuelve (AuthSuccess dict, token crudo).

    Requiere que app.tenant_id ya este fijado en la transaccion (RLS en refresh_tokens).
    """
    settings = get_settings()
    raw_token = generate_opaque_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            tenant_id=tenant_id,
            family_id=uuid.uuid4(),
            token_hash=sha256_hex(raw_token),
            expires_at=refresh_expiry(),
        )
    )
    if audit_login:
        add_audit(
            session,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id or user.id,
            entity_type="session",
            entity_id=user.id,
            action="login",
            changes=None,
            ip_address=ip,
        )
    payload = {
        "status": "authenticated",
        "access_token": create_access_token(user.id, tenant_id),
        "token_type": "Bearer",
        "expires_in": settings.ACCESS_TTL_MIN * 60,
        "user": {"id": str(user.id), "email": user.email, "full_name": user.full_name},
        "tenant": {"id": str(tenant_id), "name": tenant_name, "slug": tenant_slug},
        "role": role,
    }
    return payload, raw_token
