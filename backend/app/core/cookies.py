"""Cookie de refresh token (httpOnly) y verificacion CSRF (SEC-AU-21/24)."""
from __future__ import annotations

from fastapi import Request, Response

from ..config import get_settings
from ..errors import AppError

REFRESH_COOKIE_PATH = "/api/v1/auth"


def set_refresh_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        value=token,
        max_age=settings.REFRESH_TTL_DAYS * 24 * 60 * 60,
        path=REFRESH_COOKIE_PATH,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )


def clear_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="strict",
    )


def check_csrf(request: Request) -> None:
    """SEC-AU-24: header X-Requested-With y, si viene Origin, debe coincidir con APP_ORIGIN."""
    if request.headers.get("x-requested-with") != "XMLHttpRequest":
        raise AppError(403, "CSRF_FAILED", "Falta el header X-Requested-With.")
    origin = request.headers.get("origin")
    expected = get_settings().APP_ORIGIN.rstrip("/")
    if origin is not None and origin.rstrip("/") != expected:
        raise AppError(403, "CSRF_FAILED", "El origen de la petición no coincide.")
