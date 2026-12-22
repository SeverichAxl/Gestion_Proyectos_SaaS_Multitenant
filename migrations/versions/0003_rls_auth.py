"""Roles, grants, RLS + FORCE y funciones auth_* (SECURITY DEFINER).

Revision ID: 0003_rls_auth
Revises: 0002_extras
"""
from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0003_rls_auth"
down_revision = "0002_extras"
branch_labels = None
depends_on = None

SQL_FILE = Path(__file__).resolve().parent.parent / "sql" / "0003_rls_auth.sql"


def _run_sql_file() -> None:
    # psycopg3 sin parametros: permite multi-statement y placeholders como %I en DO blocks
    raw = op.get_bind().connection.dbapi_connection
    cursor = raw.cursor()
    cursor.execute(SQL_FILE.read_text(encoding="utf-8"))
    cursor.close()


def upgrade() -> None:
    _run_sql_file()


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS auth_accept_invitation(varchar, uuid)")
    op.execute("DROP FUNCTION IF EXISTS auth_rotate_refresh_token(varchar, varchar, timestamptz)")
    op.execute("DROP FUNCTION IF EXISTS auth_list_memberships(uuid)")
    op.execute("DROP OWNED BY app_runtime, auth_fn_owner")
    op.execute("DROP ROLE IF EXISTS app_runtime")
    op.execute("DROP ROLE IF EXISTS auth_fn_owner")
