"""Helper auth_inspect_refresh_token para detectar reutilizacion de refresh (SEC-AU-22).

Revision ID: 0005_refresh_inspect
Revises: 0004_auth_helpers
"""
from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0005_refresh_inspect"
down_revision = "0004_auth_helpers"
branch_labels = None
depends_on = None

SQL_FILE = Path(__file__).resolve().parent.parent / "sql" / "0005_refresh_inspect.sql"


def _run_sql_file() -> None:
    # psycopg3 sin parametros: permite multi-statement y placeholders como %I en DO blocks
    raw = op.get_bind().connection.dbapi_connection
    cursor = raw.cursor()
    cursor.execute(SQL_FILE.read_text(encoding="utf-8"))
    cursor.close()


def upgrade() -> None:
    _run_sql_file()


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS auth_inspect_refresh_token(varchar)")
