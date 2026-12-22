from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import EmailStr, Field

from .common import OutModel, StrictModel, UtcDateTime

InvitableRole = Literal["admin", "member", "viewer"]


class InvitationCreateIn(StrictModel):
    email: Annotated[EmailStr, Field(max_length=255)]
    role: InvitableRole = "member"


class InvitationOut(OutModel):
    id: uuid.UUID
    email: EmailStr
    role: str
    invited_by: uuid.UUID | None
    expires_at: UtcDateTime
    created_at: UtcDateTime
    dev_accept_url: str | None = None  # solo ENV=dev


class InvitationPreviewOut(OutModel):
    tenant_name: str
    email: EmailStr
    role: str
    expires_at: UtcDateTime
    user_exists: bool


class InvitationAcceptIn(StrictModel):
    token: Annotated[str, Field(min_length=1, max_length=512)]
    password: str = Field(max_length=512)
    full_name: Annotated[str, Field(min_length=1, max_length=150)] | None = None
