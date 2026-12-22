"""Configuracion centralizada via variables de entorno (SEC-SE-01)."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    ENV: Literal["dev", "test", "prod"] = "dev"

    # Base de datos: dos cadenas (SEC-SE-05)
    DATABASE_URL: str = "postgresql+psycopg://app_runtime:dev_app_pw@localhost:5433/saas"
    MIGRATION_DATABASE_URL: str | None = None
    APP_DB_PASSWORD: str | None = None

    REDIS_URL: str = "redis://localhost:6379/0"

    # JWT
    JWT_SECRET_CURRENT: str = "dev-only-secret-change-me-0123456789abcdef"
    JWT_SECRET_PREVIOUS: str | None = None
    JWT_ISSUER: str = "saas-multitenant"
    JWT_AUDIENCE: str = "saas-api"
    ACCESS_TTL_MIN: int = 15
    REFRESH_TTL_DAYS: int = 14
    INVITATION_TTL_HOURS: int = 72

    # Origen / host / cookies
    APP_ORIGIN: str = "http://localhost:8000"
    APP_HOST: str = "localhost,127.0.0.1,testserver"
    COOKIE_SECURE: bool = True
    REFRESH_COOKIE_NAME: str = "rt"
    FORWARDED_ALLOW_IPS: str | None = None
    DOCS_ENABLED: bool = False

    # Email
    EMAIL_PROVIDER: Literal["console", "smtp"] = "console"
    EMAIL_FROM: str = "no-reply@example.com"
    SMTP_URL: str | None = None

    METRICS_TOKEN: str = ""
    LOG_LEVEL: str = "INFO"

    MAX_BODY_BYTES: int = 1024 * 1024  # 1 MiB (SEC-IN-10)

    @field_validator(
        "MIGRATION_DATABASE_URL", "JWT_SECRET_PREVIOUS", "SMTP_URL", "FORWARDED_ALLOW_IPS",
        "APP_DB_PASSWORD", mode="before",
    )
    @classmethod
    def _empty_to_none(cls, value):
        if isinstance(value, str) and value.strip() == "":
            return None
        return value

    @model_validator(mode="after")
    def _validate_prod(self) -> Settings:
        """SEC-SE-02: falla al arrancar si la configuracion de prod es insegura."""
        if self.ENV != "prod":
            return self

        errors: list[str] = []
        if len(self.JWT_SECRET_CURRENT.encode("utf-8")) < 32:
            errors.append("JWT_SECRET_CURRENT debe tener al menos 32 bytes en prod")
        if self.JWT_SECRET_PREVIOUS is not None and len(self.JWT_SECRET_PREVIOUS.encode("utf-8")) < 32:
            errors.append("JWT_SECRET_PREVIOUS debe tener al menos 32 bytes en prod")
        if not self.COOKIE_SECURE:
            errors.append("COOKIE_SECURE debe ser true en prod")
        if self.DOCS_ENABLED:
            errors.append("DOCS_ENABLED debe ser false en prod")
        try:
            db_user = make_url(self.DATABASE_URL).username or ""
        except Exception:  # noqa: BLE001
            db_user = ""
        if db_user != "app_runtime":
            errors.append("DATABASE_URL debe usar el rol app_runtime (no superuser/dueno de tablas) en prod")
        if self.EMAIL_PROVIDER == "smtp" and not self.SMTP_URL:
            errors.append("SMTP_URL es obligatorio cuando EMAIL_PROVIDER=smtp")
        if not self.METRICS_TOKEN:
            errors.append("METRICS_TOKEN es obligatorio en prod")
        if not self.REFRESH_COOKIE_NAME.startswith("__Secure-"):
            errors.append("REFRESH_COOKIE_NAME debe empezar con __Secure- en prod")
        if errors:
            raise ValueError("Configuracion invalida para ENV=prod: " + "; ".join(errors))
        return self

    @property
    def app_hosts(self) -> list[str]:
        return [h.strip().lower() for h in self.APP_HOST.split(",") if h.strip()]

    @property
    def is_dev(self) -> bool:
        return self.ENV == "dev"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
