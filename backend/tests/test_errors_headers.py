"""Errores RFC 9457, cabeceras de seguridad, limites de body y T14/T15/T16 (servidor)."""
from __future__ import annotations

import json
import uuid

from fastapi.testclient import TestClient

from tests.conftest import auth, setup_team

SECURITY_HEADERS = {
    "strict-transport-security": "max-age=63072000; includeSubDomains",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
    "cross-origin-opener-policy": "same-origin",
}


def _assert_problem(resp, status: int, code: str) -> dict:
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"].startswith("application/problem+json")
    body = resp.json()
    assert body["status"] == status and body["code"] == code
    assert body["type"] == f"/problems/{code}"
    assert body["title"] and body["detail"]
    assert body["request_id"] == resp.headers["x-request-id"]
    return body


def test_security_headers_on_api_and_errors(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]

    ok = owner["client"].get("/api/v1/projects", headers=auth(owner["token"]))
    assert ok.status_code == 200
    for name, value in SECURITY_HEADERS.items():
        assert ok.headers.get(name) == value, name
    assert ok.headers.get("cache-control") == "no-store"
    assert ok.headers.get("x-request-id")
    assert "server" not in {k.lower() for k in ok.headers}
    assert "content-security-policy" not in ok.headers  # JSON no lleva CSP

    # tambien en errores (401, 404, 422)
    for resp in (
        owner["client"].get("/api/v1/projects"),
        owner["client"].get(f"/api/v1/projects/{uuid.uuid4()}", headers=auth(owner["token"])),
        owner["client"].post("/api/v1/projects", json={}, headers=auth(owner["token"])),
    ):
        for name, value in SECURITY_HEADERS.items():
            assert resp.headers.get(name) == value, (resp.status_code, name)
        assert resp.headers.get("cache-control") == "no-store"

    # /health no es /api: sin no-store obligatorio, pero si cabeceras de seguridad y request id
    health = client.get("/health/live")
    assert health.status_code == 200
    for name, value in SECURITY_HEADERS.items():
        assert health.headers.get(name) == value, name
    assert health.headers.get("x-request-id")


def test_request_id_propagation_and_validation(client):
    valid = "req-abc-12345"
    r = client.get("/health/live", headers={"X-Request-Id": valid})
    assert r.headers["x-request-id"] == valid

    for bad in ("corto", "x" * 65, "con espacio 12345", "abc$defghij", ""):
        r = client.get("/api/v1/no-existe", headers={"X-Request-Id": bad})
        rid = r.headers["x-request-id"]
        assert rid != bad and len(rid) == 32 and all(c in "0123456789abcdef" for c in rid), (bad, rid)
        assert r.json()["request_id"] == rid

    # el request_id del body coincide con el header tambien cuando se reutiliza
    r = client.get("/api/v1/no-existe", headers={"X-Request-Id": valid})
    assert r.headers["x-request-id"] == valid and r.json()["request_id"] == valid


def test_404_and_405_are_problem_json(client):
    not_found = client.get("/api/v1/no-existe", headers=auth("token-invalido"))
    _assert_problem(not_found, 404, "NOT_FOUND")
    assert "traceback" not in not_found.text.lower()

    put = client.put("/api/v1/projects")
    _assert_problem(put, 405, "METHOD_NOT_ALLOWED")
    get_login = client.get("/api/v1/auth/login")
    _assert_problem(get_login, 405, "METHOD_NOT_ALLOWED")
    # los 405/404 no caen en el fallback SPA
    assert not put.headers["content-type"].startswith("text/html")


def test_docs_disabled_in_test_env(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        resp = client.get(path)
        _assert_problem(resp, 404, "NOT_FOUND")


def test_docs_enabled_returns_openapi(monkeypatch):
    from app import main as main_module
    from app.config import get_settings

    monkeypatch.setenv("DOCS_ENABLED", "true")
    get_settings.cache_clear()
    try:
        app_docs = main_module.create_app()
        with TestClient(app_docs, base_url="http://localhost") as c:
            assert c.get("/docs").status_code == 200
            assert c.get("/redoc").status_code == 200
            spec = c.get("/openapi.json")
            assert spec.status_code == 200
            data = spec.json()
            assert data["info"]["version"] == "1.0.0"
            for path in ("/api/v1/auth/login", "/api/v1/projects", "/api/v1/projects/{project_id}/tasks",
                         "/api/v1/tasks", "/api/v1/audit-log", "/api/v1/invitations/preview", "/health/ready",
                         "/metrics"):
                assert path in data["paths"], path
    finally:
        get_settings.cache_clear()


def test_malformed_json_400(client):
    resp = client.post(
        "/api/v1/auth/login", content=b'{"email": "x@example.com", ', headers={"Content-Type": "application/json"},
    )
    body = _assert_problem(resp, 400, "MALFORMED_JSON")
    assert "request_id" in body
    # JSON valido pero no objeto
    resp2 = client.post("/api/v1/auth/login", content=b"[1, 2]", headers={"Content-Type": "application/json"})
    _assert_problem(resp2, 422, "VALIDATION_ERROR")


def test_validation_error_format(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    resp = owner["client"].post(
        "/api/v1/projects", json={"name": ""}, headers=auth(owner["token"]),
    )
    body = _assert_problem(resp, 422, "VALIDATION_ERROR")
    assert body["errors"]
    for err in body["errors"]:
        assert set(err) == {"field", "code", "message"}
        assert not err["field"].startswith(("body", "query", "path"))
    assert body["errors"][0]["field"] == "name"

    # tipo incorrecto en query + body extra
    resp = owner["client"].get("/api/v1/projects?limit=abc", headers=auth(owner["token"]))
    body = _assert_problem(resp, 422, "VALIDATION_ERROR")
    assert body["errors"][0]["field"] == "limit"

    # UUID invalido en path
    resp = owner["client"].get("/api/v1/tasks/123", headers=auth(owner["token"]))
    body = _assert_problem(resp, 422, "VALIDATION_ERROR")
    assert body["errors"][0]["field"] == "task_id"


def test_unsupported_media_type_415(client):
    resp = client.post("/api/v1/auth/login", content=b'{"email":"a@b.com"}', headers={"Content-Type": "text/plain"})
    _assert_problem(resp, 415, "UNSUPPORTED_MEDIA_TYPE")
    resp = client.post(
        "/api/v1/auth/login", data={"email": "a@b.com", "password": "x"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    _assert_problem(resp, 415, "UNSUPPORTED_MEDIA_TYPE")
    # sin Content-Type pero con body -> 415
    resp = client.post("/api/v1/auth/login", content=b"hola")
    _assert_problem(resp, 415, "UNSUPPORTED_MEDIA_TYPE")
    # DELETE con body no JSON -> 415
    resp = client.request(
        "DELETE", "/api/v1/invitations/00000000-0000-0000-0000-000000000000",
        content=b"confirm_slug=abc", headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    _assert_problem(resp, 415, "UNSUPPORTED_MEDIA_TYPE")


def test_json_with_charset_is_accepted(client):
    resp = client.post(
        "/api/v1/auth/login",
        content=json.dumps({"email": "nad@example.com", "password": "WrongPassword-123!"}).encode(),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    assert resp.status_code == 401


def test_payload_too_large_413(client):
    big = b'{"email":"' + b"a" * (1024 * 1024 + 10) + b'"}'
    resp = client.post("/api/v1/auth/login", content=big, headers={"Content-Type": "application/json"})
    _assert_problem(resp, 413, "PAYLOAD_TOO_LARGE")
    # justo por debajo del limite pasa el middleware (falla por credenciales, no por tamano):
    # se rellena con espacios JSON validos al final
    base = b'{"email":"a@example.com","password":"WrongPassword-123!"}'
    ok_size = base + b" " * (1024 * 1024 - 1 - len(base))
    assert len(ok_size) == 1024 * 1024 - 1
    resp = client.post("/api/v1/auth/login", content=ok_size, headers={"Content-Type": "application/json"})
    assert resp.status_code == 401, resp.status_code
    # exactamente 1 MiB tampoco supera el limite
    exact = base + b" " * (1024 * 1024 - len(base))
    resp = client.post("/api/v1/auth/login", content=exact, headers={"Content-Type": "application/json"})
    assert resp.status_code == 401, resp.status_code


def test_payload_too_large_413_streaming_chunked(client):
    def chunks():
        yield b'{"email":"' + b"a" * 600_000
        yield b"a" * 600_000 + b'"}'

    resp = client.post(
        "/api/v1/auth/login", content=chunks(),
        headers={"Content-Type": "application/json"},
    )
    _assert_problem(resp, 413, "PAYLOAD_TOO_LARGE")


def test_invalid_host_400(client):
    resp = client.get("/health/live", headers={"Host": "evil.example"})
    _assert_problem(resp, 400, "INVALID_HOST")
    resp = client.get("/api/v1/projects", headers={"Host": "evil.example"})
    _assert_problem(resp, 400, "INVALID_HOST")


def test_unhandled_exception_returns_generic_500(client, monkeypatch):
    from app.main import app

    async def boom():
        raise RuntimeError("secreto interno que no debe filtrarse")

    # se anade una ruta temporal directamente al router de FastAPI
    from fastapi.routing import APIRoute

    route = APIRoute("/api/v1/_boom", boom, methods=["GET"])
    app.router.routes.append(route)
    try:
        client_without_raise = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
        with client_without_raise as c:
            resp = c.get("/api/v1/_boom", headers={"X-Request-Id": "boom-req-12345"})
        body = _assert_problem(resp, 500, "INTERNAL_ERROR")
        assert resp.headers["x-request-id"] == "boom-req-12345"
        assert "secreto" not in resp.text.lower() and "traceback" not in resp.text.lower()
        assert "RuntimeError" not in resp.text
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert body["request_id"] == "boom-req-12345"
    finally:
        app.router.routes.remove(route)


def test_sqli_and_xss_payloads_treated_as_literal(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])
    xss = "<script>alert('xss')</script>"
    sqli = "'; DROP TABLE projects; --"
    created = owner["client"].post(
        "/api/v1/projects", json={"name": xss, "description": sqli}, headers=h,
    )
    assert created.status_code == 201, created.text
    assert created.json()["name"] == xss and created.json()["description"] == sqli
    # se devuelve tal cual (el frontend lo muestra como texto, nunca como HTML)
    got = owner["client"].get(f"/api/v1/projects/{created.json()['id']}", headers=h).json()
    assert got["name"] == xss
    # busquedas con payloads SQLi se tratan como literal (ILIKE escapado), sin error 500
    for q in (sqli, "%' OR '1'='1", "100%; DELETE FROM projects; --", "_"):
        resp = owner["client"].get("/api/v1/projects", params={"q": q}, headers=h)
        assert resp.status_code == 200, (q, resp.text)
    assert owner["client"].get("/api/v1/projects", headers=h).json()["total"] == 1
    # sort con inyeccion -> 422, nunca se interpola
    for sort in ("name; DROP TABLE projects", "(SELECT 1)", "name--", "-created_at, name"):
        resp = owner["client"].get("/api/v1/projects", params={"sort": sort}, headers=h)
        _assert_problem(resp, 422, "VALIDATION_ERROR")
    # la tabla sigue existiendo con su fila
    assert owner["client"].get("/api/v1/projects", headers=h).json()["total"] == 1

    # un intento de inyeccion en el path tampoco rompe
    resp = owner["client"].get("/api/v1/projects/1;DROP%20TABLE%20projects", headers=h)
    assert resp.status_code == 422


def test_spa_fallback_only_for_extensionless_get(client):
    import app.middleware as mw

    if mw.STATIC_DIR.is_dir() and (mw.STATIC_DIR / "index.html").is_file():
        page = client.get("/projects/abc")
        assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
        assert "default-src 'self'" in page.headers["content-security-policy"]
        assert "unsafe-inline" not in page.headers["content-security-policy"].split("script-src")[1].split(";")[0]
        missing_asset = client.get("/assets/no-existe.js")
        _assert_problem(missing_asset, 404, "NOT_FOUND")
        # nunca intercepta /api, /health, /metrics
        _assert_problem(client.get("/api/v1/no-existe"), 404, "NOT_FOUND")
        assert client.get("/health/live").headers["content-type"].startswith("application/json")
    else:
        resp = client.get("/projects/abc")
        _assert_problem(resp, 404, "NOT_FOUND")


def test_error_catalog_codes_and_mapping_unit():
    """Cubre el mapeo de SQLSTATE y el catalogo de codigos del Dia 4 sec. 6.2/6.3."""
    from app.errors import TITLES, AppError, constraint_of, sqlstate_of
    from app.schemas.common import Page
    from app.schemas.projects import ProjectOut

    expected_codes = {
        "MALFORMED_JSON", "UNAUTHENTICATED", "TOKEN_EXPIRED", "INVALID_CREDENTIALS", "REFRESH_INVALID",
        "FORBIDDEN", "CSRF_FAILED", "NO_ACTIVE_MEMBERSHIP", "TENANT_INACTIVE", "NOT_FOUND",
        "INVITATION_INVALID", "METHOD_NOT_ALLOWED", "EMAIL_TAKEN", "PROJECT_NAME_TAKEN",
        "INVITATION_ALREADY_PENDING", "ALREADY_MEMBER", "LAST_OWNER", "VERSION_CONFLICT", "PROJECT_ARCHIVED",
        "PAYLOAD_TOO_LARGE", "UNSUPPORTED_MEDIA_TYPE", "VALIDATION_ERROR", "WEAK_PASSWORD",
        "ASSIGNEE_NOT_ACTIVE", "REFERENCE_INVALID", "CONFIRMATION_MISMATCH", "RATE_LIMITED",
        "INTERNAL_ERROR", "SERVICE_UNAVAILABLE",
    }
    assert expected_codes <= set(TITLES)

    class Orig:
        def __init__(self, sqlstate: str, constraint: str | None = None) -> None:
            self.sqlstate = sqlstate
            if constraint:
                class Diag:
                    constraint_name = constraint

                self.diag = Diag()
            else:
                self.diag = None

        def __str__(self) -> str:
            return "error de prueba"

    class FakeDBError(Exception):
        def __init__(self, orig) -> None:
            super().__init__("db")
            self.orig = orig

    err = FakeDBError(Orig("23505", "projects_tenant_name_active_uq"))
    assert sqlstate_of(err) == "23505" and constraint_of(err) == "projects_tenant_name_active_uq"
    assert sqlstate_of(FakeDBError(Orig("42501"))) == "42501"
    exc = AppError(409, "VERSION_CONFLICT", meta={"current_version": 3})
    assert exc.status == 409 and exc.code == "VERSION_CONFLICT" and exc.meta == {"current_version": 3}

    # Page y ProjectOut exponen exactamente los campos del contrato
    assert set(Page[ProjectOut].model_fields) == {"items", "total", "limit", "offset"}
    assert set(ProjectOut.model_fields) == {
        "id", "name", "description", "status", "created_by", "created_at", "updated_at",
    }
