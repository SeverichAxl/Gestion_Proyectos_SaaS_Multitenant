"""Rate limiting en Redis: ventana fija con INCR + EXPIRE (pipeline transaccional).

Claves: rl:{scope}:{id}:{ventana}. Fail-closed en auth, fail-open con alerta en el resto.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import structlog

from . import redis_client
from .errors import AppError
from .metrics import ratelimit_hits_total

log = structlog.get_logger("app.ratelimit")


class RateLimitBackendDown(Exception):
    def __init__(self, scope: str) -> None:
        self.scope = scope
        super().__init__(f"redis down ({scope})")


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    reset: int
    retry_after: int
    scope: str

    def headers(self) -> dict[str, str]:
        headers = {
            "RateLimit-Limit": str(self.limit),
            "RateLimit-Remaining": str(max(self.remaining, 0)),
            "RateLimit-Reset": str(self.reset),
        }
        if not self.allowed:
            headers["Retry-After"] = str(self.retry_after)
        return headers


def check_limit(scope: str, key_id: str, limit: int, window_seconds: int) -> RateLimitResult:
    now = int(time.time())
    window_id = now // window_seconds
    redis_key = f"rl:{scope}:{key_id}:{window_id}"
    try:
        client = redis_client.get_redis()
        pipe = client.pipeline(transaction=True)
        pipe.incr(redis_key)
        pipe.expire(redis_key, window_seconds + 1)
        count, _ = pipe.execute()
    except Exception as exc:  # noqa: BLE001 - cualquier fallo de Redis es backend_down
        raise RateLimitBackendDown(scope) from exc

    count = int(count)
    reset = (window_id + 1) * window_seconds
    retry_after = max(1, reset - now)
    remaining = limit - count
    return RateLimitResult(
        allowed=count <= limit,
        limit=limit,
        remaining=max(remaining, 0),
        reset=reset,
        retry_after=retry_after,
        scope=scope,
    )


def _register_hit(scope: str) -> None:
    ratelimit_hits_total.labels(scope=scope).inc()
    log.warning("ratelimit.hit", scope=scope)


def rate_limited_error(scope: str, *, retry_after: int, limit: int, reset: int | None = None) -> AppError:
    """Registra el evento/métrica y devuelve el AppError 429 (no lo lanza)."""
    _register_hit(scope)
    now = int(time.time())
    headers = {
        "Retry-After": str(max(1, retry_after)),
        "RateLimit-Limit": str(limit),
        "RateLimit-Remaining": "0",
        "RateLimit-Reset": str(reset if reset is not None else now + max(1, retry_after)),
    }
    return AppError(429, "RATE_LIMITED", headers=headers, meta={"retry_after": max(1, retry_after)})


def backend_down_error(scope: str) -> AppError:
    log.warning("ratelimit.backend_down", scope=scope)
    return AppError(503, "SERVICE_UNAVAILABLE", headers={"Retry-After": "1"})


def enforce(
    scope: str,
    key_id: str,
    limit: int,
    window_seconds: int,
    *,
    fail_closed: bool = False,
) -> RateLimitResult | None:
    """Aplica un limite; lanza AppError 429/503. Devuelve None si fail-open sin Redis."""
    try:
        result = check_limit(scope, key_id, limit, window_seconds)
    except RateLimitBackendDown:
        log.warning("ratelimit.backend_down", scope=scope)
        if fail_closed:
            raise backend_down_error(scope) from None
        return None
    if not result.allowed:
        raise rate_limited_error(
            scope, retry_after=result.retry_after, limit=result.limit, reset=result.reset,
        )
    return result


def redis_safe(scope: str, fn, *args, fail_closed: bool = True):
    """Ejecuta una operacion Redis convirtiendo fallos en 503 (o None si fail-open)."""
    try:
        return fn(*args)
    except RateLimitBackendDown:
        log.warning("ratelimit.backend_down", scope=scope)
        if fail_closed:
            raise backend_down_error(scope) from None
        return None


# ---------------------------------------------------------------------------
# Lockout de login: 10 fallos en 15 min -> bloqueo 15 min (Dia 3 sec. 7)
# ---------------------------------------------------------------------------

_FAIL_WINDOW = 15 * 60
_MAX_FAILURES = 10
_LOCK_SECONDS = 15 * 60


def _record_login_failure(email_hash: str) -> None:
    try:
        client = redis_client.get_redis()
        fail_key = f"rl:login_fail:{email_hash}:{int(time.time()) // _FAIL_WINDOW}"
        pipe = client.pipeline(transaction=True)
        pipe.incr(fail_key)
        pipe.expire(fail_key, _FAIL_WINDOW + 1)
        count, _ = pipe.execute()
        if int(count) >= _MAX_FAILURES:
            client.set(f"rl:login_lock:{email_hash}", "1", ex=_LOCK_SECONDS)
    except Exception as exc:  # noqa: BLE001
        raise RateLimitBackendDown("login:lockout") from exc


def _login_lock_ttl(email_hash: str) -> int:
    try:
        client = redis_client.get_redis()
        ttl = client.ttl(f"rl:login_lock:{email_hash}")
        return int(ttl) if ttl and int(ttl) > 0 else 0
    except Exception as exc:  # noqa: BLE001
        raise RateLimitBackendDown("login:lockout") from exc


def _clear_login_failures(email_hash: str) -> None:
    try:
        client = redis_client.get_redis()
        client.delete(f"rl:login_lock:{email_hash}")
    except Exception as exc:  # noqa: BLE001
        raise RateLimitBackendDown("login:lockout") from exc


def record_login_failure(email_hash: str) -> None:
    redis_safe("login:lockout", _record_login_failure, email_hash, fail_closed=True)


def login_lock_ttl(email_hash: str) -> int:
    return redis_safe("login:lockout", _login_lock_ttl, email_hash, fail_closed=True) or 0


def clear_login_failures(email_hash: str) -> None:
    redis_safe("login:lockout", _clear_login_failures, email_hash, fail_closed=True)
