"""Engine, sesiones y set_config de tenant (RLS)."""
from __future__ import annotations

import uuid
from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings

_settings = get_settings()

engine = create_engine(
    _settings.DATABASE_URL,
    pool_size=10,
    max_overflow=10,
    pool_pre_ping=True,
    pool_recycle=1800,
    connect_args={"connect_timeout": 5, "application_name": "saas-api"},
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """Dependencia FastAPI: una sesion/transaccion por request."""
    session = SessionLocal()
    try:
        yield session
        if session.in_transaction():
            session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def set_tenant(session: Session, tenant_id: uuid.UUID | str) -> None:
    """Fija app.tenant_id para la transaccion actual (SEC-AZ-03).

    Debe ejecutarse ANTES de cualquier consulta a tablas con RLS.
    """
    session.execute(
        text("SELECT set_config('app.tenant_id', :tid, true)"),
        {"tid": str(tenant_id)},
    )


def pool_in_use() -> int:
    try:
        return int(engine.pool.checkedout())  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return 0
