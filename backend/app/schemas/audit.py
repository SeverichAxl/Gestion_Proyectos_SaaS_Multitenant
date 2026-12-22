from __future__ import annotations

import uuid
from typing import Any

from .common import OutModel, UtcDateTime


class AuditEntryOut(OutModel):
    id: int
    actor_user_id: uuid.UUID | None
    entity_type: str
    entity_id: uuid.UUID
    action: str
    changes: dict[str, Any] | None
    ip_address: str | None
    created_at: UtcDateTime
