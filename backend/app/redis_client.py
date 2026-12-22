"""Cliente Redis perezoso (timeouts cortos para fallar rapido)."""
from __future__ import annotations

import redis

from .config import get_settings

_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    global _client
    if _client is None:
        settings = get_settings()
        _client = redis.Redis.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
            decode_responses=True,
        )
    return _client


def reset_client() -> None:
    global _client
    _client = None
