"""Funciones SECURITY DEFINER pre-tenant y timeouts del rol app_runtime.

Revision ID: 0004_auth_helpers
Revises: 0003_rls_auth
"""
from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0004_auth_helpers"
down_revision = "0003_rls_auth"
branch_labels = None
depends_on = None

SQL_FILE = Path(__file__).resolve().parent.parent / "sql" / "0004_auth_helpers.sql"


def _run_sql_file() -> None:
    # psycopg3 sin parametros: permite multi-statement y placeholders como %I en DO blocks
    raw = op.get_bind().connection.dbapi_connection
    cursor = raw.cursor()
    cursor.execute(SQL_FILE.read_text(encoding="utf-8"))
    cursor.close()


def upgrade() -> None:
    _run_sql_file()


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS auth_revoke_all_user_tokens(uuid)")
    op.execute("DROP FUNCTION IF EXISTS auth_revoke_refresh_family(varchar)")
    op.execute("DROP FUNCTION IF EXISTS auth_preview_invitation(varchar)")
