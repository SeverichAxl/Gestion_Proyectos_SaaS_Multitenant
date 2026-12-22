"""Esquema base v2 (ER del Dia 2).

Revision ID: 0001_schema
Revises:
"""
from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0001_schema"
down_revision = None
branch_labels = None
depends_on = None

SQL_FILE = Path(__file__).resolve().parent.parent / "sql" / "0001_schema.sql"


def _run_sql_file() -> None:
    # psycopg3 sin parametros: permite multi-statement y placeholders como %I en DO blocks
    raw = op.get_bind().connection.dbapi_connection
    cursor = raw.cursor()
    cursor.execute(SQL_FILE.read_text(encoding="utf-8"))
    cursor.close()


def upgrade() -> None:
    _run_sql_file()


def downgrade() -> None:
    op.execute(
        "DROP TABLE IF EXISTS audit_log, tasks, projects, refresh_tokens, "
        "invitations, memberships, users, tenants CASCADE"
    )
