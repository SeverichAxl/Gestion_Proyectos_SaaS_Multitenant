from __future__ import annotations

import uuid
from typing import Literal

from pydantic import EmailStr, model_validator

from .common import OutModel, StrictModel, UtcDateTime

MemberRole = Literal["owner", "admin", "member", "viewer"]
MemberStatus = Literal["active", "suspended", "removed"]


class MemberOut(OutModel):
    user_id: uuid.UUID
    full_name: str
    email: EmailStr | None = None  # se omite si el rol no tiene member:read_email
    role: MemberRole
    status: MemberStatus
    joined_at: UtcDateTime


class MemberUpdateIn(StrictModel):
    role: MemberRole | None = None
    status: Literal["active", "suspended"] | None = None

    @model_validator(mode="after")
    def _validate(self) -> MemberUpdateIn:
        for field in ("role", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} no puede ser null")
        if self.role is None and self.status is None:
            raise ValueError("Debes indicar al menos role o status")
        return self
