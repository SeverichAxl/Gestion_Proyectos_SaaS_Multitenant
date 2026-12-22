from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .common import OutModel, StrictModel, UtcDateTime

TaskStatus = Literal["todo", "in_progress", "blocked", "done"]
TaskPriority = Annotated[int, Field(ge=1, le=4)]


class TaskCreateIn(StrictModel):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    description: Annotated[str, Field(max_length=10000)] | None = None
    status: TaskStatus = "todo"
    priority: TaskPriority = 2
    assignee_id: uuid.UUID | None = None
    due_date: date | None = None


class TaskUpdateIn(StrictModel):
    version: int = Field(ge=1)
    title: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    description: Annotated[str, Field(max_length=10000)] | None = None
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    assignee_id: uuid.UUID | None = None
    due_date: date | None = None

    @model_validator(mode="after")
    def _validate(self) -> TaskUpdateIn:
        for field in ("title", "status", "priority"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} no puede ser null")
        if not (self.model_fields_set - {"version"}):
            raise ValueError("Debes enviar al menos un campo para actualizar")
        return self


class TaskOut(OutModel):
    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    description: str | None
    status: TaskStatus
    priority: int
    assignee_id: uuid.UUID | None
    created_by: uuid.UUID
    due_date: date | None
    version: int
    created_at: UtcDateTime
    updated_at: UtcDateTime
