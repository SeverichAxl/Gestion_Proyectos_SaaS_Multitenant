from __future__ import annotations

import uuid
from typing import Annotated

from pydantic import Field

from .common import OutModel, StrictModel, UtcDateTime


class TenantOut(OutModel):
    id: uuid.UUID
    name: str
    slug: str
    plan: str
    status: str
    created_at: UtcDateTime


class TenantUpdateIn(StrictModel):
    name: Annotated[str, Field(min_length=1, max_length=150)]


class DeleteTenantIn(StrictModel):
    confirm_slug: Annotated[str, Field(min_length=1, max_length=60)]
