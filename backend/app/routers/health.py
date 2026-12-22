"""Operacion: /health/live, /health/ready y /metrics (Dia 4 sec. 4 y 7)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import redis_client
from ..core.auth import public_access, verify_metrics_token
from ..db import get_session, pool_in_use
from ..errors import problem_response
from ..metrics import db_pool_in_use

router = APIRouter(tags=["operations"])


@router.get("/health/live", dependencies=[Depends(public_access)])
def health_live():
    return {"status": "ok"}


@router.get("/health/ready", dependencies=[Depends(public_access)])
def health_ready(session: Session = Depends(get_session)):
    db_ok = True
    redis_ok = True
    try:
        session.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    try:
        redis_ok = bool(redis_client.get_redis().ping())
    except Exception:  # noqa: BLE001
        redis_ok = False

    if db_ok and redis_ok:
        return {"status": "ok"}
    # Sin detalles en el cuerpo (Dia 4 sec. 4)
    return problem_response(status=503, code="SERVICE_UNAVAILABLE", detail="El servicio no está listo.")


@router.get("/metrics", dependencies=[Depends(verify_metrics_token)])
def metrics():
    db_pool_in_use.set(pool_in_use())
    data = generate_latest()
    return Response(content=data, media_type=CONTENT_TYPE_LATEST)


__all__ = ["router", "JSONResponse"]
