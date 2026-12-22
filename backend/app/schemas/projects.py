from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .common import OutModel, StrictModel, UtcDateTime

ProjectStatus = Literal["active", "archived"]


class ProjectCreateIn(StrictModel):
    name: Annotated[str, Field(min_length=1, max_length=150)]
    description: Annotated[str, Field(max_length=10000)] | None = None


class ProjectUpdateIn(StrictModel):
    name: Annotated[str, Field(min_length=1, max_length=150)] | None = None
    description: Annotated[str, Field(max_length=10000)] | None = None
    status: ProjectStatus | None = None

    @model_validator(mode="after")
    def _validate(self) -> ProjectUpdateIn:
        for field in ("name", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} no puede ser null")
        return self


class ProjectOut(OutModel):
    id: uuid.UUID
    name: str
    description: str | None
    status: ProjectStatus
    created_by: uuid.UUID
    created_at: UtcDateTime
    updated_at: UtcDateTime
