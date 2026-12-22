from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import EmailStr, Field

from .common import OutModel, StrictModel

RoleLiteral = Literal["owner", "admin", "member", "viewer"]


class RegisterIn(StrictModel):
    email: Annotated[EmailStr, Field(max_length=255)]
    password: str = Field(max_length=512)
    full_name: Annotated[str, Field(min_length=1, max_length=150)]
    tenant_name: Annotated[str, Field(min_length=1, max_length=150)]


class LoginIn(StrictModel):
    email: Annotated[EmailStr, Field(max_length=255)]
    password: str = Field(max_length=512)


class SelectTenantIn(StrictModel):
    tenant_id: uuid.UUID


class SwitchTenantIn(StrictModel):
    tenant_id: uuid.UUID


class ChangePasswordIn(StrictModel):
    current_password: str = Field(max_length=512)
    new_password: str = Field(max_length=512)


class UserOut(OutModel):
    id: uuid.UUID
    email: EmailStr
    full_name: str


class TenantBrief(OutModel):
    id: uuid.UUID
    name: str
    slug: str


class TenantOption(OutModel):
    id: uuid.UUID
    name: str
    slug: str
    role: RoleLiteral


class AuthSuccessOut(OutModel):
    status: Literal["authenticated"] = "authenticated"
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    user: UserOut
    tenant: TenantBrief
    role: RoleLiteral


class TenantSelectionOut(OutModel):
    status: Literal["tenant_selection_required"] = "tenant_selection_required"
    selection_token: str
    expires_in: int = 300
    tenants: list[TenantOption]


class MeOut(OutModel):
    user: UserOut
    tenant: TenantBrief
    role: RoleLiteral
    permissions: list[str]
