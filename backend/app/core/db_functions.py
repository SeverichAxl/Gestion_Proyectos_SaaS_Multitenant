"""Envoltorios de las funciones SQL auth_* (SECURITY DEFINER, migraciones 0003-0005).

La app nunca toca refresh_tokens ni invitaciones ajenas por otro camino.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session


def auth_list_memberships(session: Session, user_id: uuid.UUID) -> list[dict]:
    rows = session.execute(
        text("SELECT tenant_id, tenant_name, tenant_slug, role FROM auth_list_memberships(:uid)"),
        {"uid": user_id},
    ).mappings().all()
    result = [dict(r) for r in rows]
    result.sort(key=lambda r: str(r["tenant_name"]).lower())
    return result


def auth_rotate_refresh_token(
    session: Session, old_hash: str, new_hash: str, new_expires: datetime,
) -> dict | None:
    row = session.execute(
        text(
            "SELECT user_id, tenant_id, role FROM auth_rotate_refresh_token("
            ":old_hash, :new_hash, :new_expires)"
        ),
        {"old_hash": old_hash, "new_hash": new_hash, "new_expires": new_expires},
    ).mappings().first()
    return dict(row) if row else None


def auth_accept_invitation(session: Session, token_hash: str, user_id: uuid.UUID) -> dict | None:
    row = session.execute(
        text("SELECT tenant_id, role FROM auth_accept_invitation(:token_hash, :user_id)"),
        {"token_hash": token_hash, "user_id": user_id},
    ).mappings().first()
    return dict(row) if row else None


def auth_preview_invitation(session: Session, token_hash: str) -> dict | None:
    row = session.execute(
        text(
            "SELECT tenant_name, invited_email, invited_role, expires_at, user_exists "
            "FROM auth_preview_invitation(:token_hash)"
        ),
        {"token_hash": token_hash},
    ).mappings().first()
    return dict(row) if row else None


def auth_revoke_refresh_family(session: Session, token_hash: str) -> int:
    value = session.execute(
        text("SELECT auth_revoke_refresh_family(:token_hash)"),
        {"token_hash": token_hash},
    ).scalar()
    return int(value or 0)


def auth_revoke_all_user_tokens(session: Session, user_id: uuid.UUID) -> int:
    value = session.execute(
        text("SELECT auth_revoke_all_user_tokens(:user_id)"),
        {"user_id": user_id},
    ).scalar()
    return int(value or 0)


def auth_inspect_refresh_token(session: Session, token_hash: str) -> dict | None:
    """Helper 0005: metadatos del refresh para detectar reutilizacion (SEC-AU-22)."""
    row = session.execute(
        text(
            "SELECT user_id, tenant_id, family_id, revoked_at, expires_at "
            "FROM auth_inspect_refresh_token(:token_hash)"
        ),
        {"token_hash": token_hash},
    ).mappings().first()
    return dict(row) if row else None
