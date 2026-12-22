"""Endpoints /api/v1/tasks y /api/v1/projects/{id}/tasks (Dia 4 sec. 4 - Tareas)."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session

from ..core.audit import add_audit
from ..core.auth import AuthContext, deny_access, require
from ..core.authz import can_delete_task, can_update_task
from ..core.helpers import escape_like, utcnow
from ..db import get_session
from ..errors import AppError
from ..models import Membership, Project, Task
from ..schemas.common import Page
from ..schemas.tasks import TaskCreateIn, TaskOut, TaskStatus, TaskUpdateIn

router = APIRouter(tags=["tasks"])

TaskSort = Literal[
    "created_at", "-created_at",
    "updated_at", "-updated_at",
    "title", "-title",
    "status", "-status",
    "priority", "-priority",
    "due_date", "-due_date",
]
_TASK_SORT_COLUMNS = {
    "created_at": Task.created_at,
    "updated_at": Task.updated_at,
    "title": Task.title,
    "status": Task.status,
    "priority": Task.priority,
    "due_date": Task.due_date,
}


def _task_out(task: Task) -> TaskOut:
    return TaskOut(
        id=task.id,
        project_id=task.project_id,
        title=task.title,
        description=task.description,
        status=task.status,  # type: ignore[arg-type]
        priority=task.priority,
        assignee_id=task.assignee_id,
        created_by=task.created_by,
        due_date=task.due_date,
        version=task.version,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def _apply_task_sort(stmt, sort: str):
    desc = sort.startswith("-")
    column = _TASK_SORT_COLUMNS[sort.lstrip("-")]
    ordered = column.desc() if desc else column.asc()
    tie = Task.id.desc() if desc else Task.id.asc()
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


def _load_task(session: Session, tenant_id: uuid.UUID, task_id: uuid.UUID) -> tuple[Task, str] | None:
    """Carga tarea + estado del proyecto; tarea/proyecto borrados son inaccesibles (404)."""
    row = session.execute(
        select(Task, Project.status)
        .join(
            Project,
            and_(Project.tenant_id == Task.tenant_id, Project.id == Task.project_id),
        )
        .where(
            Task.id == task_id,
            Task.tenant_id == tenant_id,
            Task.deleted_at.is_(None),
            Project.deleted_at.is_(None),
        )
    ).first()
    if row is None:
        return None
    return row[0], row[1]


def _validate_assignee(session: Session, tenant_id: uuid.UUID, assignee_id: uuid.UUID) -> None:
    """SEC-AZ-16: el asignado debe tener membership active (FOR SHARE)."""
    member = session.execute(
        select(Membership.id)
        .where(
            Membership.tenant_id == tenant_id,
            Membership.user_id == assignee_id,
            Membership.status == "active",
        )
        .with_for_update(read=True)
    ).first()
    if member is None:
        raise AppError(422, "ASSIGNEE_NOT_ACTIVE")


@router.get("/projects/{project_id}/tasks", response_model=Page[TaskOut])
def list_project_tasks(
    project_id: uuid.UUID,
    status_filter: Annotated[TaskStatus | None, Query(alias="status")] = None,
    assignee_id: uuid.UUID | None = None,
    priority: Annotated[int | None, Query(ge=1, le=4)] = None,
    due_before: date | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: TaskSort = "-created_at",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ctx: AuthContext = Depends(require("task:read")),
    session: Session = Depends(get_session),
):
    _get_project(session, ctx.tenant_id, project_id)  # 404 si no existe / otro tenant / borrado

    filters = [
        Task.tenant_id == ctx.tenant_id,
        Task.project_id == project_id,
        Task.deleted_at.is_(None),
    ]
    if status_filter is not None:
        filters.append(Task.status == status_filter)
    if assignee_id is not None:
        filters.append(Task.assignee_id == assignee_id)
    if priority is not None:
        filters.append(Task.priority == priority)
    if due_before is not None:
        filters.append(Task.due_date <= due_before)
    if q:
        filters.append(Task.title.ilike(escape_like(q), escape="\\"))

    total = session.scalar(select(func.count()).select_from(Task).where(*filters)) or 0
    stmt = _apply_task_sort(select(Task).where(*filters), sort).limit(limit).offset(offset)
    rows = session.scalars(stmt).all()
    return {"items": [_task_out(t) for t in rows], "total": total, "limit": limit, "offset": offset}


@router.post("/projects/{project_id}/tasks", status_code=201, response_model=TaskOut)
def create_task(
    project_id: uuid.UUID,
    body: TaskCreateIn,
    response: Response,
    ctx: AuthContext = Depends(require("task:create")),
    session: Session = Depends(get_session),
):
    project = _get_project(session, ctx.tenant_id, project_id)
    if project.status == "archived":
        raise AppError(409, "PROJECT_ARCHIVED")
    if body.assignee_id is not None:
        _validate_assignee(session, ctx.tenant_id, body.assignee_id)

    task = Task(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        project_id=project_id,
        title=body.title,
        description=body.description,
        status=body.status,
        priority=body.priority,
        assignee_id=body.assignee_id,
        created_by=ctx.user_id,
        due_date=body.due_date,
        version=1,
    )
    session.add(task)
    session.flush()
    add_audit(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        entity_type="task",
        entity_id=task.id,
        action="create",
        changes={
            "title": {"old": None, "new": task.title},
            "description": {"old": None, "new": task.description},
            "status": {"old": None, "new": task.status},
            "priority": {"old": None, "new": task.priority},
            "assignee_id": {"old": None, "new": str(task.assignee_id) if task.assignee_id else None},
            "due_date": {"old": None, "new": task.due_date.isoformat() if task.due_date else None},
        },
        ip_address=ctx.ip,
    )
    session.commit()
    response.headers["Location"] = f"/api/v1/tasks/{task.id}"
    return _task_out(task)


@router.get("/tasks", response_model=Page[TaskOut])
def list_my_tasks(
    assignee: Literal["me"] | None = None,
    status_filter: Annotated[TaskStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ctx: AuthContext = Depends(require("task:read")),
    session: Session = Depends(get_session),
):
    filters = [Task.tenant_id == ctx.tenant_id, Task.deleted_at.is_(None), Project.deleted_at.is_(None)]
    if assignee == "me":
        filters.append(Task.assignee_id == ctx.user_id)
    if status_filter is not None:
        filters.append(Task.status == status_filter)

    base = select(Task).join(
        Project, and_(Project.tenant_id == Task.tenant_id, Project.id == Task.project_id),
    ).where(*filters)
    count_stmt = select(func.count()).select_from(Task).join(
        Project, and_(Project.tenant_id == Task.tenant_id, Project.id == Task.project_id),
    ).where(*filters)
    total = session.scalar(count_stmt) or 0
    rows = session.scalars(
        base.order_by(Task.created_at.desc(), Task.id.desc()).limit(limit).offset(offset)
    ).all()
    return {"items": [_task_out(t) for t in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/tasks/{task_id}", response_model=TaskOut)
def get_task(
    task_id: uuid.UUID,
    ctx: AuthContext = Depends(require("task:read")),
    session: Session = Depends(get_session),
):
    loaded = _load_task(session, ctx.tenant_id, task_id)
    if loaded is None:
        raise AppError(404, "NOT_FOUND")
    task, _project_status = loaded
    return _task_out(task)


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(
    task_id: uuid.UUID,
    body: TaskUpdateIn,
    ctx: AuthContext = Depends(require("task:update")),
    session: Session = Depends(get_session),
):
    loaded = _load_task(session, ctx.tenant_id, task_id)
    if loaded is None:
        raise AppError(404, "NOT_FOUND")
    task, project_status = loaded

    # SEC-AZ-11: member solo si es creador o asignado
    if not can_update_task(ctx.principal, task.created_by, task.assignee_id):
        deny_access(ctx, "task:update")

    if project_status == "archived":
        raise AppError(409, "PROJECT_ARCHIVED")

    fields = body.model_fields_set - {"version"}
    values: dict = {}
    changes: dict = {}

    def _apply(field: str, new_value, old_value) -> None:
        if field in fields and new_value != old_value:
            values[field] = new_value
            changes[field] = {"old": old_value, "new": new_value}

    _apply("title", body.title, task.title)
    _apply("description", body.description, task.description)
    _apply("status", body.status, task.status)
    _apply("priority", body.priority, task.priority)
    _apply("due_date", body.due_date, task.due_date)
    assignee_changed = "assignee_id" in fields and body.assignee_id != task.assignee_id
    if assignee_changed:
        if body.assignee_id is not None:
            _validate_assignee(session, ctx.tenant_id, body.assignee_id)
        values["assignee_id"] = body.assignee_id
        changes["assignee_id"] = {"old": task.assignee_id, "new": body.assignee_id}

    # Concurrencia optimista (ADR-022): UPDATE ... WHERE version = :v, version + 1
    stmt = (
        update(Task)
        .where(
            Task.id == task_id,
            Task.tenant_id == ctx.tenant_id,
            Task.version == body.version,
            Task.deleted_at.is_(None),
        )
        .values(**values, version=Task.version + 1, updated_at=utcnow())
        .returning(Task.id)
        .execution_options(synchronize_session=False)
    )
    updated_id = session.scalar(stmt)
    if updated_id is None:
        current_version = session.scalar(
            select(Task.version).where(
                Task.id == task_id,
                Task.tenant_id == ctx.tenant_id,
                Task.deleted_at.is_(None),
            )
        )
        if current_version is None:
            raise AppError(404, "NOT_FOUND")
        raise AppError(
            409, "VERSION_CONFLICT",
            "La tarea fue modificada por otra persona.",
            meta={"current_version": current_version},
        )

    updated = session.get(Task, updated_id, populate_existing=True)
    assert updated is not None

    serializable_changes = {
        k: {
            "old": str(v["old"]) if isinstance(v["old"], uuid.UUID) else v["old"],
            "new": str(v["new"]) if isinstance(v["new"], uuid.UUID) else v["new"],
        }
        for k, v in changes.items()
    }
    audit_changes = None
    if serializable_changes:
        if "due_date" in serializable_changes:
            for side in ("old", "new"):
                val = serializable_changes["due_date"][side]
                if isinstance(val, date):
                    serializable_changes["due_date"][side] = val.isoformat()
        audit_changes = serializable_changes
        add_audit(
            session,
            tenant_id=ctx.tenant_id,
            actor_user_id=ctx.user_id,
            entity_type="task",
            entity_id=task_id,
            action="update",
            changes=audit_changes,
            ip_address=ctx.ip,
        )
    session.commit()
    return _task_out(updated)


@router.delete("/tasks/{task_id}", status_code=204)
def delete_task(
    task_id: uuid.UUID,
    ctx: AuthContext = Depends(require("task:delete")),
    session: Session = Depends(get_session),
):
    loaded = _load_task(session, ctx.tenant_id, task_id)
    if loaded is None:
        raise AppError(404, "NOT_FOUND")
    task, _project_status = loaded
    # SEC-AZ-11: member solo puede borrar si es creador
    if not can_delete_task(ctx.principal, task.created_by):
        deny_access(ctx, "task:delete")

    now = utcnow()
    task.deleted_at = now
    add_audit(
        session,
        tenant_id=ctx.tenant_id,
        actor_user_id=ctx.user_id,
        entity_type="task",
        entity_id=task.id,
        action="delete",
        changes={"deleted_at": {"old": None, "new": now.isoformat()}},
        ip_address=ctx.ip,
    )
    session.commit()
    return Response(status_code=204)
