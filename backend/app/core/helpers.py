"""Utilidades comunes (slug, email, LIKE escape, IP)."""
from __future__ import annotations

import re
import secrets
import unicodedata
from datetime import datetime, timezone

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Tenant


def normalize_email(email: str) -> str:
    """SEC-AU-03: strip + lower antes de guardar/buscar."""
    return email.strip().lower()


def escape_like(value: str) -> str:
    """SEC-IN-05: escapa % y _ para usar en ILIKE :pattern ESCAPE '\\'."""
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    normalized = normalized.lower()
    normalized = re.sub(r"[^a-z0-9]+", "-", normalized)
    normalized = re.sub(r"-{2,}", "-", normalized).strip("-")
    return (normalized[:48] or "tenant").strip("-") or "tenant"


def generate_unique_slug(session: Session, tenant_name: str, *, randomize: bool = False) -> str:
    base = slugify(tenant_name)[:36].strip("-") or "tenant"
    if not randomize:
        exists = session.scalar(select(Tenant.id).where(Tenant.slug == base))
        if not exists:
            return base
    for _ in range(8):
        suffix = secrets.token_hex(3)  # 6 hex chars
        candidate = f"{base}-{suffix}"[:60]
        if not session.scalar(select(Tenant.id).where(Tenant.slug == candidate)):
            return candidate
    # ultimo recurso: sufijo largo aleatorio
    return f"t-{secrets.token_hex(12)}"


def client_ip(request: Request) -> str | None:
    ip = getattr(request.state, "client_ip", None)
    if ip:
        return ip
    return request.client.host if request.client else None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
