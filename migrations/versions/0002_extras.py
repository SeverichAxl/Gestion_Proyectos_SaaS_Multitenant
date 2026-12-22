"""Indices unicos parciales, lower(email) y triggers de updated_at.

Revision ID: 0002_extras
Revises: 0001_schema
"""
from __future__ import annotations

from pathlib import Path

from alembic import op

revision = "0002_extras"
down_revision = "0001_schema"
branch_labels = None
depends_on = None

SQL_FILE = Path(__file__).resolve().parent.parent / "sql" / "0002_extras.sql"


def _run_sql_file() -> None:
    # psycopg3 sin parametros: permite multi-statement y placeholders como %I en DO blocks
    raw = op.get_bind().connection.dbapi_connection
    cursor = raw.cursor()
    cursor.execute(SQL_FILE.read_text(encoding="utf-8"))
    cursor.close()


def upgrade() -> None:
    _run_sql_file()


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS tasks_updated_at ON tasks")
    op.execute("DROP TRIGGER IF EXISTS projects_updated_at ON projects")
    op.execute("DROP TRIGGER IF EXISTS memberships_updated_at ON memberships")
    op.execute("DROP TRIGGER IF EXISTS users_updated_at ON users")
    op.execute("DROP TRIGGER IF EXISTS tenants_updated_at ON tenants")
    op.execute("DROP FUNCTION IF EXISTS set_updated_at()")
    op.execute("DROP INDEX IF EXISTS invitations_pending_uq")
    op.execute("DROP INDEX IF EXISTS projects_tenant_name_active_uq")
    op.execute("DROP INDEX IF EXISTS users_email_lower_uq")
