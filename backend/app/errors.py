"""Errores RFC 9457 (application/problem+json) y mapeo de errores de PostgreSQL.

Unico lugar donde se construyen respuestas de error y donde se traducen
IntegrityError / DBAPIError (Dia 4 sec. 6).
"""
from __future__ import annotations

import uuid

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .metrics import tenant_isolation_violation_total

log = structlog.get_logger("app.errors")

PROBLEM_CONTENT_TYPE = "application/problem+json"

TITLES: dict[str, str] = {
    "MALFORMED_JSON": "JSON inválido",
    "UNAUTHENTICATED": "No autenticado",
    "TOKEN_EXPIRED": "Token expirado",
    "INVALID_CREDENTIALS": "Credenciales inválidas",
    "REFRESH_INVALID": "Sesión inválida",
    "FORBIDDEN": "Acceso denegado",
    "CSRF_FAILED": "Verificación CSRF fallida",
    "NO_ACTIVE_MEMBERSHIP": "Sin espacio de trabajo activo",
    "TENANT_INACTIVE": "Espacio de trabajo inactivo",
    "NOT_FOUND": "Recurso no encontrado",
    "INVITATION_INVALID": "Invitación inválida",
    "METHOD_NOT_ALLOWED": "Método no permitido",
    "EMAIL_TAKEN": "Correo ya registrado",
    "PROJECT_NAME_TAKEN": "Nombre de proyecto ya usado",
    "INVITATION_ALREADY_PENDING": "Invitación pendiente",
    "ALREADY_MEMBER": "Ya es miembro",
    "LAST_OWNER": "Último owner",
    "VERSION_CONFLICT": "Conflicto de versión",
    "PROJECT_ARCHIVED": "Proyecto archivado",
    "PAYLOAD_TOO_LARGE": "Cuerpo demasiado grande",
    "UNSUPPORTED_MEDIA_TYPE": "Tipo de contenido no soportado",
    "VALIDATION_ERROR": "Datos inválidos",
    "WEAK_PASSWORD": "Contraseña débil",
    "ASSIGNEE_NOT_ACTIVE": "Asignado no disponible",
    "REFERENCE_INVALID": "Referencia inválida",
    "CONFIRMATION_MISMATCH": "Confirmación incorrecta",
    "RATE_LIMITED": "Demasiadas solicitudes",
    "INTERNAL_ERROR": "Error interno",
    "SERVICE_UNAVAILABLE": "Servicio no disponible",
    "INVALID_HOST": "Host no permitido",
}

DETAILS: dict[str, str] = {
    "MALFORMED_JSON": "El cuerpo de la petición no es un JSON válido.",
    "UNAUTHENTICATED": "Necesitas iniciar sesión.",
    "TOKEN_EXPIRED": "Tu sesión expiró. Vuelve a intentarlo.",
    "INVALID_CREDENTIALS": "Correo o contraseña incorrectos.",
    "REFRESH_INVALID": "Tu sesión no es válida. Inicia sesión de nuevo.",
    "FORBIDDEN": "No tienes permiso para realizar esta acción.",
    "CSRF_FAILED": "No se pudo verificar el origen de la petición.",
    "NO_ACTIVE_MEMBERSHIP": "No perteneces a ningún espacio de trabajo activo.",
    "TENANT_INACTIVE": "El espacio de trabajo no está activo.",
    "NOT_FOUND": "El recurso solicitado no existe.",
    "INVITATION_INVALID": "La invitación no es válida, venció o ya fue usada.",
    "METHOD_NOT_ALLOWED": "El método HTTP no está permitido para esta ruta.",
    "EMAIL_TAKEN": "Ya existe una cuenta con ese correo.",
    "PROJECT_NAME_TAKEN": "Ya existe un proyecto con ese nombre.",
    "INVITATION_ALREADY_PENDING": "Ya hay una invitación pendiente para ese correo.",
    "ALREADY_MEMBER": "Ese correo ya pertenece a un miembro del espacio de trabajo.",
    "LAST_OWNER": "El espacio de trabajo debe conservar al menos un owner activo.",
    "VERSION_CONFLICT": "La tarea fue modificada por otra persona.",
    "PROJECT_ARCHIVED": "No se pueden modificar tareas de un proyecto archivado.",
    "PAYLOAD_TOO_LARGE": "El cuerpo de la petición supera el tamaño máximo permitido.",
    "UNSUPPORTED_MEDIA_TYPE": "El cuerpo debe enviarse como application/json.",
    "VALIDATION_ERROR": "Revisa los campos indicados.",
    "WEAK_PASSWORD": "La contraseña debe tener entre 12 y 128 caracteres y no puede ser común.",
    "ASSIGNEE_NOT_ACTIVE": "La persona asignada no es un miembro activo del espacio de trabajo.",
    "REFERENCE_INVALID": "Alguna referencia de la petición no es válida.",
    "CONFIRMATION_MISMATCH": "El slug de confirmación no coincide.",
    "RATE_LIMITED": "Demasiadas solicitudes. Intenta de nuevo más tarde.",
    "INTERNAL_ERROR": "Ocurrió un error inesperado. Intenta de nuevo.",
    "SERVICE_UNAVAILABLE": "El servicio no está disponible temporalmente. Intenta de nuevo.",
    "INVALID_HOST": "El host de la petición no está permitido.",
}

# Constraint -> codigo de conflicto (Dia 4 sec. 6.3)
_UNIQUE_CONSTRAINTS: dict[str, str] = {
    "users_email_lower_uq": "EMAIL_TAKEN",
    "users_email_uq": "EMAIL_TAKEN",
    "users_email_key": "EMAIL_TAKEN",
    "projects_tenant_name_active_uq": "PROJECT_NAME_TAKEN",
    "invitations_pending_uq": "INVITATION_ALREADY_PENDING",
    "memberships_tenant_user_uq": "ALREADY_MEMBER",
}

_STATUS_TO_CODE: dict[int, str] = {
    400: "VALIDATION_ERROR",
    401: "UNAUTHENTICATED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "VALIDATION_ERROR",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    503: "SERVICE_UNAVAILABLE",
}


class AppError(Exception):
    """Error de negocio con codigo estable del catalogo."""

    def __init__(
        self,
        status: int,
        code: str,
        detail: str | None = None,
        *,
        title: str | None = None,
        meta: dict | None = None,
        errors: list[dict] | None = None,
        headers: dict[str, str] | None = None,
        clear_cookie: bool = False,
    ) -> None:
        self.status = status
        self.code = code
        self.detail = detail
        self.title = title
        self.meta = meta
        self.errors = errors
        self.headers = headers
        self.clear_cookie = clear_cookie
        super().__init__(f"{status} {code}: {detail or ''}")


def problem_response(
    *,
    status: int,
    code: str,
    detail: str | None = None,
    title: str | None = None,
    request_id: str | None = None,
    errors: list[dict] | None = None,
    meta: dict | None = None,
    headers: dict[str, str] | None = None,
    clear_cookie: bool = False,
) -> JSONResponse:
    rid = request_id or uuid.uuid4().hex
    payload: dict = {
        "type": f"/problems/{code}",
        "title": title or TITLES.get(code, "Error"),
        "status": status,
        "code": code,
        "detail": detail or DETAILS.get(code, "Ocurrió un error."),
        "request_id": rid,
    }
    if errors:
        payload["errors"] = errors
    if meta:
        payload["meta"] = meta

    response_headers = {"X-Request-Id": rid}
    if headers:
        response_headers.update(headers)
    response = JSONResponse(
        status_code=status,
        content=payload,
        media_type=PROBLEM_CONTENT_TYPE,
        headers=response_headers,
    )
    if clear_cookie:
        from .core.cookies import clear_refresh_cookie  # import local para evitar ciclo

        clear_refresh_cookie(response)
    return response


def request_id_of(request: Request | None) -> str | None:
    if request is None:
        return None
    return getattr(request.state, "request_id", None)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return problem_response(
        status=exc.status,
        code=exc.code,
        detail=exc.detail,
        title=exc.title,
        request_id=request_id_of(request),
        errors=exc.errors,
        meta=exc.meta,
        headers=exc.headers,
        clear_cookie=exc.clear_cookie,
    )


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    raw_errors = list(exc.errors())
    rid = request_id_of(request)

    if any(err.get("type") == "json_invalid" for err in raw_errors):
        return problem_response(
            status=400, code="MALFORMED_JSON", request_id=rid,
            detail="El cuerpo de la petición no es un JSON válido.",
        )

    errors: list[dict] = []
    for err in raw_errors:
        loc = list(err.get("loc", ()))
        if loc and loc[0] in ("body", "query", "path", "header", "cookie"):
            loc = loc[1:]
        field = ".".join(str(part) for part in loc) or "body"
        errors.append({
            "field": field,
            "code": str(err.get("type", "invalid")),
            "message": str(err.get("msg", "Valor inválido")),
        })
    return problem_response(
        status=422, code="VALIDATION_ERROR", request_id=rid, errors=errors,
    )


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    status = exc.status_code
    if status >= 500:
        code = "INTERNAL_ERROR" if status == 500 else "SERVICE_UNAVAILABLE"
    else:
        code = _STATUS_TO_CODE.get(status, "VALIDATION_ERROR")
    headers = dict(exc.headers) if exc.headers else None
    return problem_response(status=status, code=code, request_id=request_id_of(request), headers=headers)


async def integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
    state = sqlstate_of(exc)
    constraint = constraint_of(exc)
    rid = request_id_of(request)
    log.warning("db.integrity_error", sqlstate=state, constraint=constraint, request_id=rid)
    if state == "23505":
        code = _UNIQUE_CONSTRAINTS.get(constraint)
        if code == "EMAIL_TAKEN":
            return problem_response(status=409, code=code, request_id=rid,
                                    detail="Ya existe una cuenta con ese correo.")
        if code:
            return problem_response(status=409, code=code, request_id=rid)
        if constraint == "tenants_slug_uq":
            return problem_response(status=503, code="SERVICE_UNAVAILABLE", request_id=rid,
                                    detail="No se pudo completar el registro. Intenta de nuevo.",
                                    headers={"Retry-After": "1"})
        return problem_response(status=422, code="VALIDATION_ERROR", request_id=rid,
                                detail="Los datos entran en conflicto con un registro existente.")
    if state == "23503":
        return problem_response(status=422, code="REFERENCE_INVALID", request_id=rid)
    if state == "23514":
        return problem_response(status=422, code="VALIDATION_ERROR", request_id=rid)
    return problem_response(status=500, code="INTERNAL_ERROR", request_id=rid)


async def dbapi_error_handler(request: Request, exc: DBAPIError) -> JSONResponse:
    state = sqlstate_of(exc)
    rid = request_id_of(request)
    if state == "42501":
        tenant_isolation_violation_total.inc()
        log.critical(
            "tenant.isolation.violation",
            request_id=rid,
            sqlstate=state,
            route=_route_template(request),
        )
        return problem_response(status=500, code="INTERNAL_ERROR", request_id=rid)
    if state in ("40001", "40P01", "57014", "55P03"):
        return problem_response(
            status=503, code="SERVICE_UNAVAILABLE", request_id=rid, headers={"Retry-After": "1"},
        )
    if exc.connection_invalidated or _looks_like_connection_error(exc):
        log.error("db.unavailable", request_id=rid, sqlstate=state)
        return problem_response(
            status=503, code="SERVICE_UNAVAILABLE", request_id=rid, headers={"Retry-After": "1"},
        )
    log.error("db.unexpected_error", request_id=rid, sqlstate=state)
    return problem_response(status=500, code="INTERNAL_ERROR", request_id=rid)


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", "unmatched")


def _looks_like_connection_error(exc: DBAPIError) -> bool:
    text = str(getattr(exc, "orig", exc)).lower()
    markers = ("connection", "server closed", "timeout expired", "could not connect", "too many connections")
    return any(marker in text for marker in markers)


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    rid = request_id_of(request)
    log.error(
        "unhandled_exception",
        request_id=rid,
        route=_route_template(request),
        method=request.method,
        exc_info=exc,
    )
    return problem_response(status=500, code="INTERNAL_ERROR", request_id=rid)


def sqlstate_of(exc: BaseException) -> str | None:
    orig = getattr(exc, "orig", None)
    if orig is None:
        return None
    state = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return str(state) if state else None


def constraint_of(exc: BaseException) -> str:
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    if diag is not None:
        name = getattr(diag, "constraint_name", None)
        if name:
            return str(name)
    sql = str(orig) if orig is not None else ""
    # respaldo: buscar "constraint \"nombre\""
    marker = 'constraint "'
    if marker in sql:
        return sql.split(marker, 1)[1].split('"', 1)[0]
    return ""


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(IntegrityError, integrity_error_handler)
    app.add_exception_handler(DBAPIError, dbapi_error_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
