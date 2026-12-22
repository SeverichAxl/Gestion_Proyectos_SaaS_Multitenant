"""Provision idempotente del rol runtime (Dia 4 sec. 8.3).

Conecta con MIGRATION_DATABASE_URL (rol migrador) y ejecuta:
    ALTER ROLE app_runtime WITH LOGIN PASSWORD '<APP_DB_PASSWORD>'
construyendo la sentencia con psycopg.sql.Literal (ALTER ROLE no admite parametros enlazados).
"""
from __future__ import annotations

import os
import sys

import psycopg
from psycopg import sql


def _psycopg_url(url: str) -> str:
    return (
        url.replace("postgresql+psycopg://", "postgresql://")
        .replace("postgresql+psycopg2://", "postgresql://")
        .replace("postgres://", "postgresql://")
    )


def main() -> int:
    migration_url = os.environ.get("MIGRATION_DATABASE_URL")
    password = os.environ.get("APP_DB_PASSWORD")
    if not migration_url:
        print("ERROR: MIGRATION_DATABASE_URL es obligatorio", file=sys.stderr)
        return 1
    if not password:
        print("ERROR: APP_DB_PASSWORD es obligatorio", file=sys.stderr)
        return 1

    with psycopg.connect(_psycopg_url(migration_url), autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = 'app_runtime'")
            if cur.fetchone() is None:
                cur.execute("CREATE ROLE app_runtime NOLOGIN")
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = 'auth_fn_owner'")
            if cur.fetchone() is None:
                cur.execute("CREATE ROLE auth_fn_owner NOLOGIN BYPASSRLS")
            cur.execute(
                sql.SQL("ALTER ROLE app_runtime WITH LOGIN PASSWORD {}").format(sql.Literal(password))
            )
    print("provision_roles: app_runtime con LOGIN OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
