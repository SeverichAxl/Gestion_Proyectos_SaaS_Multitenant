"""Insercion de filas en audit_log dentro de la misma transaccion del cambio."""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from ..models import AuditLog

VALID_ACTIONS = ("create", "update", "delete", "login", "role_change", "invite")


def add_audit(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    entity_type: str,
    entity_id: uuid.UUID,
    action: str,
    changes: dict | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    """SEC-LG-01: cambios de negocio/membresia, en la misma transaccion.

    `changes` solo guarda {campo: {old, new}}; nunca passwords ni tokens.
    """
    if action not in VALID_ACTIONS:
        raise ValueError(f"accion de auditoria invalida: {action}")
    entry = AuditLog(
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        entity_type=entity_type[:50],
        entity_id=entity_id,
        action=action,
        changes=changes,
        ip_address=(ip_address[:45] if ip_address else None),
    )
    session.add(entry)
    return entry
