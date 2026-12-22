"""Unico lugar donde se decide acceso (RBAC + reglas ABAC). Dia 3 sec. 5.

Todo lo que no este en PERMISSIONS esta denegado (deny-by-default).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    owner = "owner"
    admin = "admin"
    member = "member"
    viewer = "viewer"


ALL_ROLES: set[Role] = {Role.owner, Role.admin, Role.member, Role.viewer}

PERMISSIONS: dict[str, set[Role]] = {
    "tenant:read": ALL_ROLES,
    "tenant:update": {Role.owner, Role.admin},
    "tenant:delete": {Role.owner},
    "member:read": ALL_ROLES,
    "member:read_email": {Role.owner, Role.admin},
    "member:invite": {Role.owner, Role.admin},
    "member:update": {Role.owner, Role.admin},
    "member:remove": {Role.owner, Role.admin},
    "invitation:read": {Role.owner, Role.admin},
    "invitation:revoke": {Role.owner, Role.admin},
    "project:read": ALL_ROLES,
    "project:create": {Role.owner, Role.admin, Role.member},
    "project:update": {Role.owner, Role.admin, Role.member},   # member: ABAC creador
    "project:archive": {Role.owner, Role.admin, Role.member},  # member: ABAC creador
    "project:delete": {Role.owner, Role.admin},
    "task:read": ALL_ROLES,
    "task:create": {Role.owner, Role.admin, Role.member},
    "task:update": {Role.owner, Role.admin, Role.member},      # member: ABAC creador/asignado
    "task:delete": {Role.owner, Role.admin, Role.member},      # member: ABAC creador
    "audit:read": {Role.owner, Role.admin},
}


def has_permission(role: Role | str, permission: str) -> bool:
    allowed = PERMISSIONS.get(permission)
    if allowed is None:
        return False  # permiso no declarado -> denegado
    try:
        return Role(str(role)) in allowed
    except ValueError:
        return False


def permissions_for(role: Role | str) -> list[str]:
    r = Role(str(role))
    return sorted(perm for perm, roles in PERMISSIONS.items() if r in roles)


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    role: Role


# ---------------------------------------------------------------------------
# Reglas ABAC (SEC-AZ-10..16). Funciones puras: reciben datos ya cargados.
# ---------------------------------------------------------------------------

def can_edit_project(principal: Principal, created_by: uuid.UUID) -> bool:
    """SEC-AZ-10: member solo si es creador; viewer nunca (ya lo bloquea RBAC)."""
    if principal.role in (Role.owner, Role.admin):
        return True
    if principal.role == Role.member:
        return created_by == principal.user_id
    return False


def can_update_task(
    principal: Principal, created_by: uuid.UUID, assignee_id: uuid.UUID | None,
) -> bool:
    """SEC-AZ-11: member solo si es creador o asignado."""
    if principal.role in (Role.owner, Role.admin):
        return True
    if principal.role == Role.member:
        return principal.user_id == created_by or principal.user_id == assignee_id
    return False


def can_delete_task(principal: Principal, created_by: uuid.UUID) -> bool:
    """SEC-AZ-11: member solo si es creador."""
    if principal.role in (Role.owner, Role.admin):
        return True
    if principal.role == Role.member:
        return principal.user_id == created_by
    return False


def can_invite_with_role(actor_role: Role, invited_role: str) -> bool:
    """SEC-AZ-12: admin no puede invitar con rol admin."""
    if actor_role == Role.owner:
        return invited_role in ("admin", "member", "viewer")
    if actor_role == Role.admin:
        return invited_role in ("member", "viewer")
    return False


def can_manage_member(
    actor_role: Role,
    target_role: str,
    new_role: str | None,
) -> bool:
    """SEC-AZ-12: owner gestiona cualquier rol; admin solo member<->viewer."""
    if actor_role == Role.owner:
        return True
    if actor_role == Role.admin:
        target_ok = target_role in ("member", "viewer")
        new_ok = new_role is None or new_role in ("member", "viewer")
        return target_ok and new_ok
    return False
