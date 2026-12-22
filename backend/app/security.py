"""Primitivas criptograficas: Argon2id, JWT HS256 con kid, tokens opacos."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from .config import get_settings
from .errors import AppError

_settings = get_settings()

# Argon2id con parametros por defecto de argon2-cffi (SEC-AU-01)
_hasher = PasswordHasher()

# Hash dummy para verificar en tiempo constante cuando el usuario no existe (SEC-AU-04)
DUMMY_PASSWORD_HASH = _hasher.hash("dummy-password-for-timing-equalization-only")

COMMON_PASSWORDS_PATH = Path(__file__).resolve().parent / "data" / "common_passwords.txt"


@lru_cache(maxsize=1)
def _common_passwords() -> frozenset[str]:
    try:
        with COMMON_PASSWORDS_PATH.open("r", encoding="utf-8-sig") as fh:
            return frozenset(line.strip().lower() for line in fh if line.strip())
    except OSError:
        return frozenset()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except Exception:  # noqa: BLE001
        return False


def validate_password_strength(password: str) -> None:
    """SEC-AU-02: 12-128 chars, sin reglas de composicion, rechaza comunes."""
    if not isinstance(password, str) or not (12 <= len(password) <= 128):
        raise AppError(
            422, "WEAK_PASSWORD",
            "La contraseña debe tener entre 12 y 128 caracteres.",
        )
    if password.lower() in _common_passwords():
        raise AppError(
            422, "WEAK_PASSWORD",
            "Esa contraseña es demasiado común. Elige una diferente.",
        )


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_opaque_token() -> str:
    """Refresh token / token de invitacion: 32 bytes aleatorios url-safe."""
    return secrets.token_urlsafe(32)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _encode(payload: dict, kid: str = "current") -> str:
    return jwt.encode(
        payload,
        _settings.JWT_SECRET_CURRENT,
        algorithm="HS256",
        headers={"kid": kid},
    )


def create_access_token(user_id: uuid.UUID, tenant_id: uuid.UUID) -> str:
    now = _now()
    ttl = timedelta(minutes=_settings.ACCESS_TTL_MIN)
    payload = {
        "iss": _settings.JWT_ISSUER,
        "aud": _settings.JWT_AUDIENCE,
        "sub": str(user_id),
        "tid": str(tenant_id),
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
        "typ": "access",
    }
    return _encode(payload, kid="current")


def create_selection_token(user_id: uuid.UUID) -> str:
    """SEC-AU-11: token de seleccion de tenant, 5 min, sin tid."""
    now = _now()
    payload = {
        "iss": _settings.JWT_ISSUER,
        "aud": _settings.JWT_AUDIENCE,
        "sub": str(user_id),
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=300)).timestamp()),
        "typ": "select_tenant",
    }
    return _encode(payload, kid="current")


def _key_for_kid(kid: str | None) -> str | None:
    if kid == "current":
        return _settings.JWT_SECRET_CURRENT
    if kid == "previous" and _settings.JWT_SECRET_PREVIOUS:
        return _settings.JWT_SECRET_PREVIOUS
    return None


def decode_token(token: str, expected_typ: str) -> dict:
    """Valida firma HS256 (kid current/previous), iss, aud, exp y typ."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise AppError(401, "UNAUTHENTICATED") from exc

    if header.get("alg") != "HS256":
        raise AppError(401, "UNAUTHENTICATED")
    key = _key_for_kid(header.get("kid"))
    if not key:
        raise AppError(401, "UNAUTHENTICATED")

    required = ["exp", "iat", "iss", "aud", "sub", "jti", "typ"]
    try:
        payload = jwt.decode(
            token,
            key,
            algorithms=["HS256"],
            audience=_settings.JWT_AUDIENCE,
            issuer=_settings.JWT_ISSUER,
            options={"require": required, "verify_signature": True},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(401, "TOKEN_EXPIRED") from exc
    except jwt.PyJWTError as exc:
        raise AppError(401, "UNAUTHENTICATED") from exc

    if payload.get("typ") != expected_typ:
        raise AppError(401, "UNAUTHENTICATED")
    return payload


def parse_uuid_claim(payload: dict, claim: str) -> uuid.UUID:
    value = payload.get(claim)
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise AppError(401, "UNAUTHENTICATED") from exc


def extract_bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise AppError(401, "UNAUTHENTICATED")
    token = authorization[len("Bearer "):].strip()
    if not token:
        raise AppError(401, "UNAUTHENTICATED")
    return token
