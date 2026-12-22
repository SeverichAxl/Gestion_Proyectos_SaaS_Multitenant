"""Endpoints /api/v1/projects (Dia 4 sec. 4 - Proyectos)."""
from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.audit import add_audit
from ..core.auth import AuthContext, deny_access, require
from ..core.authz import can_edit_project
from ..core.helpers import escape_like, utcnow
from ..db import get_session
from ..errors import AppError
from ..models import Project
from ..schemas.common import Page
from ..schemas.projects import ProjectCreateIn, ProjectOut, ProjectStatus, ProjectUpdateIn

router = APIRouter(prefix="/projects", tags=["projects"])

PROJECT_SORTS = (
    "created_at", "-created_at",
    "updated_at", "-updated_at",
    "name", "-name",
    "status", "-status",
)
ProjectSort = Literal[
    "created_at", "-created_at",
    "updated_at", "-updated_at",
    "name", "-name",
    "status", "-status",
]


def _project_out(project: Project) -> ProjectOut:
    return ProjectOut(
        id=project.id,
        name=project.name,
        description=project.description,
        status=project.status,  # type: ignore[arg-type]
        created_by=project.created_by,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _apply_sort(stmt, sort: str):
    desc = sort.startswith("-")
    field = sort.lstrip("-")
    columns = {
        "created_at": Project.created_at,
        "updated_at": Project.updated_at,
        "name": Project.name,
        "status": Project.status,
    }
    column = columns[field]  # lista blanca, nunca se interpola entrada del usuario
    ordered = column.desc() if desc else column.asc()
    tie = Project.id.desc() if desc else Project.id.asc()
    return stmt.order_by(ordered, tie)


def _get_project(session: Session, tenant_id: uuid.UUID, project_id: uuid.UUID) -> Project:
    project = session.scalar(
        select(Project).where(
            Project.id == project_id,
            Project.tenant_id == tenant_id,
            Project.deleted_at.is_(None),
        )
    )
    if project is None:
        raise AppError(404, "NOT_FOUND")
    return project


@router.get("", response_model=Page[ProjectOut])
def list_projects(
    status_filter: Annotated[ProjectStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: ProjectSort = "-created_at",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ctx: AuthContext = Depends(require("project:read")),
    session: Session = Depends(get_session),
):
    filters = [Project.tenant_id == ctx.tenant_id, Project.deleted_at.is_(None)]
    if status_filter is not None:
        filters.append(Project.status == status_filter)
    if q:
        filters.append(Project.name.ilike(escape_like(q), escape="\\"))

    total = session.scalar(select(func.count()).select_from(Project).where(*filters)) or 0
    stmt = _apply_sort(select(Project).where(*filters), sort).limit(limit).offset(offset)
    rows = session.scalars(stmt).all()
    return {"items": [_project_out(p) for p in rows], "total": total, "limit": limit, "offset": offset}


@router.post("", status_code=201, response_model=ProjectOut)
def create_project(
    body: ProjectCreateIn,
    response: Response,
    ctx: AuthContext = Depends(require("project:create")),
    session: Session = Depends(get_session),
):
    project = Project(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        name=body.name,
        description=body.description,
        status="active",
        created_by=ctx.user_id,
    )
    session.add(project)
    session.flush()  # projects_tenant_name_active_uq -> 409 PROJECT_NAME_TAKEN
    add_audit(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        entity_type="project",
        entity_id=project.id,
        action="create",
        changes={
            "name": {"old": None, "new": project.name},
            "description": {"old": None, "new": project.description},
        },
        ip_address=ctx.ip,
    )
    session.commit()
    response.headers["Location"] = f"/api/v1/projects/{project.id}"
    return _project_out(project)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: uuid.UUID,
    ctx: AuthContext = Depends(require("project:read")),
    session: Session = Depends(get_session),
):
    return _project_out(_get_project(session, ctx.tenant_id, project_id))


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: uuid.UUID,
    body: ProjectUpdateIn,
    ctx: AuthContext = Depends(require("project:update")),
    session: Session = Depends(get_session),
):
    project = _get_project(session, ctx.tenant_id, project_id)
    # SEC-AZ-10: member solo puede editar/archivar sus propios proyectos
    if not can_edit_project(ctx.principal, project.created_by):
        deny_access(ctx, "project:update")

    fields = body.model_fields_set
    changes: dict = {}
    if "name" in fields and body.name != project.name:
        changes["name"] = {"old": project.name, "new": body.name}
        project.name = body.name  # type: ignore[assignment]
    if "description" in fields and body.description != project.description:
        changes["description"] = {"old": project.description, "new": body.description}
        project.description = body.description
    if "status" in fields and body.status != project.status:
        changes["status"] = {"old": project.status, "new": body.status}
        project.status = body.status  # type: ignore[assignment]

    if changes:
        session.flush()  # projects_tenant_name_active_uq -> 409 PROJECT_NAME_TAKEN
        add_audit(
            session,
            tenant_id=ctx.tenant_id,
            actor_user_id=ctx.user_id,
            entity_type="project",
            entity_id=project.id,
            action="update",
            changes=changes,
            ip_address=ctx.ip,
        )
    session.commit()
    return _project_out(project)


@router.delete("/{project_id}", status_code=204)
def delete_project(
    project_id: uuid.UUID,
    ctx: AuthContext = Depends(require("project:delete")),
    session: Session = Depends(get_session),
):
    project = _get_project(session, ctx.tenant_id, project_id)
    now = utcnow()
    project.deleted_at = now
    add_audit(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        entity_type="project",
        entity_id=project.id,
        action="delete",
        changes={"deleted_at": {"old": None, "new": now.isoformat()}},
        ip_address=ctx.ip,
    )
    session.commit()
    return Response(status_code=204)
