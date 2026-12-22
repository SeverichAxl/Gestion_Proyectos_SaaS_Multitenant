"""Operacion y contrato: T17 (introspeccion de rutas), T18 (prod), health, metrics y cookies."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest
from fastapi.responses import Response
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.core.authz import PERMISSIONS
from app.core.cookies import clear_refresh_cookie, set_refresh_cookie
from app.main import app
from tests.conftest import SETTINGS, STRONG_PASSWORD, auth, register_ok

# ---------------------------------------------------------------------------
# T17 - Introspeccion de app.routes (SEC-AZ-21)
# ---------------------------------------------------------------------------

API = "/api/v1"

# Lista explicita de rutas publicas del contrato (Dia 3 SEC-AZ-21):
# /auth/register, /auth/login, /auth/refresh, /auth/logout, /invitations/preview,
# /invitations/accept, /health/* (solo live/ready; /metrics usa METRICS_TOKEN).
PUBLIC_ROUTES = {
    ("POST", f"{API}/auth/register"),
    ("POST", f"{API}/auth/login"),
    ("POST", f"{API}/auth/refresh"),
    ("POST", f"{API}/auth/logout"),
    ("GET", f"{API}/invitations/preview"),
    ("POST", f"{API}/invitations/accept"),
    ("GET", "/health/live"),
    ("GET", "/health/ready"),
}

# Rutas que exigen sesion pero no un permiso del mapa RBAC (utilidades de la propia sesion):
# authenticated_only -> access JWT (get_auth_context); selection_token -> selection token;
# self_authenticated -> METRICS_TOKEN.
SESSION_ROUTES = {
    ("POST", f"{API}/auth/select-tenant"): "selection_token",
    ("GET", f"{API}/auth/me"): "authenticated_only",
    ("POST", f"{API}/auth/switch-tenant"): "authenticated_only",
    ("POST", f"{API}/auth/change-password"): "authenticated_only",
    ("GET", "/metrics"): "self_authenticated",
}

# Mapa esperado (metodo, ruta) -> permiso RBAC declarado con require(...)
EXPECTED_PERMISSIONS = {
    ("GET", f"{API}/tenant"): "tenant:read",
    ("PATCH", f"{API}/tenant"): "tenant:update",
    ("DELETE", f"{API}/tenant"): "tenant:delete",
    ("GET", f"{API}/members"): "member:read",
    ("PATCH", f"{API}/members/{{user_id}}"): "member:update",
    ("DELETE", f"{API}/members/{{user_id}}"): "member:remove",
    ("POST", f"{API}/invitations"): "member:invite",
    ("GET", f"{API}/invitations"): "invitation:read",
    ("DELETE", f"{API}/invitations/{{invitation_id}}"): "invitation:revoke",
    ("POST", f"{API}/invitations/{{invitation_id}}/resend"): "member:invite",
    ("GET", f"{API}/projects"): "project:read",
    ("POST", f"{API}/projects"): "project:create",
    ("GET", f"{API}/projects/{{project_id}}"): "project:read",
    ("PATCH", f"{API}/projects/{{project_id}}"): "project:update",
    ("DELETE", f"{API}/projects/{{project_id}}"): "project:delete",
    ("GET", f"{API}/projects/{{project_id}}/tasks"): "task:read",
    ("POST", f"{API}/projects/{{project_id}}/tasks"): "task:create",
    ("GET", f"{API}/tasks"): "task:read",
    ("GET", f"{API}/tasks/{{task_id}}"): "task:read",
    ("PATCH", f"{API}/tasks/{{task_id}}"): "task:update",
    ("DELETE", f"{API}/tasks/{{task_id}}"): "task:delete",
    ("GET", f"{API}/audit-log"): "audit:read",
}

_MARKERS = ("permission", "is_public", "selection_token", "authenticated_only", "self_authenticated")


def _collect_markers(dependant) -> dict[str, set]:
    """Recorre el arbol de dependencias de una ruta y recoge los marcadores de authn/authz."""
    found: dict[str, set] = {name: set() for name in _MARKERS}
    stack = [dependant]
    while stack:
        current = stack.pop()
        call = getattr(current, "call", None)
        if call is not None:
            for name in _MARKERS:
                value = getattr(call, name, None)
                if value:
                    found[name].add(value)
        stack.extend(getattr(current, "dependencies", []) or [])
    return found


_DOCS_PATHS = ("/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc")


def _api_routes() -> list[tuple[str, set[str], object]]:
    """Aplana app.routes a (path, methods, dependant).

    FastAPI >= 0.168 guarda routers incluidos como _IncludedRouter perezosos; sus
    contextos efectivos ya llevan el prefijo y las dependencias del include. Para
    versiones antiguas app.routes ya contiene APIRoute planos.
    """
    routes: list[tuple[str, set[str], object]] = []
    for route in app.routes:
        if isinstance(route, APIRoute):
            if route.path not in _DOCS_PATHS:
                routes.append((route.path, set(route.methods), route.dependant))
        elif hasattr(route, "effective_route_contexts"):
            for effective in route.effective_route_contexts():
                if effective.path not in _DOCS_PATHS:
                    routes.append((effective.path, set(effective.methods), effective.dependant))
        else:
            # Starlette Route/WebSocketRoute etc.: se inspeccionan para no ocultar rutas
            path = getattr(route, "path", None)
            if path is not None and path not in _DOCS_PATHS and getattr(route, "methods", None):
                raise AssertionError(f"ruta no FastAPI sin marcadores de auth: {path}")
    return routes


def test_t17_every_route_declares_auth_marker_public_list_and_permissions():
    classified: dict[tuple[str, str], str] = {}
    duplicates: list[tuple[str, str]] = []

    for path, methods, dependant in _api_routes():
        for method in sorted(methods - {"HEAD", "OPTIONS"}):
            key = (method, path)
            if key in classified:
                duplicates.append(key)
            markers = _collect_markers(dependant)
            permissions = markers["permission"]
            is_public = bool(markers["is_public"])
            session_markers = {
                name for name in ("selection_token", "authenticated_only", "self_authenticated")
                if markers[name]
            }

            # una ruta nunca es publica y con permiso/sesion a la vez
            assert not (is_public and (permissions or session_markers)), (key, markers)
            # a lo sumo un permiso y un marcador de sesion
            assert len(permissions) <= 1, (key, permissions)
            assert len(session_markers) <= 1, (key, session_markers)

            if is_public:
                assert not permissions and not session_markers, (key, markers)
                classified[key] = "public"
            elif permissions:
                permission = next(iter(permissions))
                assert permission in PERMISSIONS, (key, permission)
                # las rutas con require() anidan get_auth_context (authenticated_only)
                assert session_markers <= {"authenticated_only"}, (key, session_markers)
                classified[key] = f"perm:{permission}"
            elif session_markers:
                classified[key] = next(iter(session_markers))
            else:
                # T17: ruta no publica sin permiso ni marcador de sesion -> falla
                raise AssertionError(f"ruta sin declaracion de authn/authz: {key}")

    assert not duplicates, duplicates

    # 1) la lista de rutas publicas es exactamente la del contrato (sin extras)
    public_found = {key for key, kind in classified.items() if kind == "public"}
    assert public_found == PUBLIC_ROUTES

    # 2) las rutas de sesion son exactamente las previstas, con su marcador correcto
    session_found = {key: kind for key, kind in classified.items() if kind in set(SESSION_ROUTES.values())}
    assert session_found == SESSION_ROUTES

    # 3) toda otra ruta declara el permiso exacto del mapa RBAC y este existe en PERMISSIONS
    perm_found = {
        key: kind.removeprefix("perm:") for key, kind in classified.items() if kind.startswith("perm:")
    }
    assert perm_found == EXPECTED_PERMISSIONS
    assert set(perm_found.values()) <= set(PERMISSIONS)
    for permission in perm_found.values():
        assert PERMISSIONS[permission], permission

    # 4) cobertura total: ninguna ruta quedo sin clasificar y el conteo cuadra
    total = len(public_found) + len(session_found) + len(perm_found)
    assert total == len(classified) == len(_api_routes())
    # los unicos permisos sin ruta propia son los que se comprueban dentro del handler
    used = set(perm_found.values())
    assert set(PERMISSIONS) - used == {"member:read_email", "project:archive"}


def test_t17_route_markers_are_not_inherited_by_unrelated_routers():
    """Cada ruta con permiso expone su permiso exacto en el arbol de dependencias."""
    by_key = {}
    for path, methods, dependant in _api_routes():
        for method in methods - {"HEAD", "OPTIONS"}:
            by_key[(method, path)] = _collect_markers(dependant)

    for (method, path), permission in EXPECTED_PERMISSIONS.items():
        markers = by_key[(method, path)]
        assert markers["permission"] == {permission}, (method, path, markers)
    # las rutas publicas no arrastran get_auth_context ni verify_metrics_token
    for key in PUBLIC_ROUTES:
        markers = by_key[key]
        assert not markers["permission"]
        assert not markers["self_authenticated"]
        assert not markers["selection_token"]
    # /metrics no admite access JWT ni selection token: solo self_authenticated
    metrics_markers = by_key[("GET", "/metrics")]
    assert metrics_markers["self_authenticated"] == {True}
    assert not metrics_markers["authenticated_only"] and not metrics_markers["is_public"]


def test_t17_unknown_permission_cannot_be_registered():
    from app.core.auth import require

    with pytest.raises(RuntimeError):
        require("does:not-exist")


# ---------------------------------------------------------------------------
# T18 - Configuracion de produccion (SEC-SE-02)
# ---------------------------------------------------------------------------

def _prod_env(**overrides) -> dict:
    base = {
        "ENV": "prod",
        "DATABASE_URL": "postgresql+psycopg://app_runtime:super-secret-db-pass@db:5432/saas",
        "MIGRATION_DATABASE_URL": None,
        "APP_DB_PASSWORD": None,
        "REDIS_URL": "redis://redis:6379/0",
        "JWT_SECRET_CURRENT": "p" * 48,
        "JWT_SECRET_PREVIOUS": None,
        "COOKIE_SECURE": True,
        "DOCS_ENABLED": False,
        "APP_ORIGIN": "https://app.example.com",
        "APP_HOST": "app.example.com",
        "REFRESH_COOKIE_NAME": "__Secure-rt",
        "METRICS_TOKEN": "metrics-token-de-produccion-0123456789",
        "EMAIL_PROVIDER": "console",
        "SMTP_URL": None,
        "FORWARDED_ALLOW_IPS": None,
    }
    base.update(overrides)
    return base


def _make_settings(**overrides) -> Settings:
    return Settings(_env_file=None, **_prod_env(**overrides))


def test_t18_prod_settings_accepts_secure_configuration():
    settings = _make_settings()
    assert settings.ENV == "prod"
    assert settings.COOKIE_SECURE is True and settings.DOCS_ENABLED is False
    assert settings.app_hosts == ["app.example.com"]
    # limite exacto: 32 bytes es suficiente
    assert _make_settings(JWT_SECRET_CURRENT="s" * 32).JWT_SECRET_CURRENT == "s" * 32
    assert _make_settings(JWT_SECRET_PREVIOUS="o" * 32, JWT_SECRET_CURRENT="n" * 32).JWT_SECRET_PREVIOUS
    # SMTP con SMTP_URL si es valido en prod
    assert _make_settings(EMAIL_PROVIDER="smtp", SMTP_URL="smtps://user:pass@smtp.example.com:465").EMAIL_PROVIDER == "smtp"


@pytest.mark.parametrize(
    ("overrides", "expected_fragment"),
    [
        ({"JWT_SECRET_CURRENT": "x" * 31}, "JWT_SECRET_CURRENT"),
        ({"JWT_SECRET_CURRENT": ""}, "JWT_SECRET_CURRENT"),
        ({"JWT_SECRET_PREVIOUS": "y" * 31}, "JWT_SECRET_PREVIOUS"),
        ({"COOKIE_SECURE": False}, "COOKIE_SECURE"),
        ({"DOCS_ENABLED": True}, "DOCS_ENABLED"),
        ({"DATABASE_URL": "postgresql+psycopg://postgres:postgres@db:5432/saas"}, "app_runtime"),
        ({"DATABASE_URL": "postgresql+psycopg://saas_owner:pw@db:5432/saas"}, "app_runtime"),
        ({"METRICS_TOKEN": ""}, "METRICS_TOKEN"),
        ({"REFRESH_COOKIE_NAME": "rt"}, "__Secure-"),
        ({"REFRESH_COOKIE_NAME": "__Host-rt"}, "__Secure-"),
        ({"EMAIL_PROVIDER": "smtp", "SMTP_URL": None}, "SMTP_URL"),
        ({"EMAIL_PROVIDER": "smtp", "SMTP_URL": "   "}, "SMTP_URL"),
    ],
)
def test_t18_prod_settings_rejects_insecure_values(overrides, expected_fragment):
    with pytest.raises(ValidationError) as exc_info:
        _make_settings(**overrides)
    message = str(exc_info.value)
    assert "Configuracion invalida para ENV=prod" in message
    assert expected_fragment in message


def test_t18_prod_settings_reports_all_errors_at_once():
    with pytest.raises(ValidationError) as exc_info:
        _make_settings(
            JWT_SECRET_CURRENT="short",
            COOKIE_SECURE=False,
            DOCS_ENABLED=True,
            DATABASE_URL="postgresql+psycopg://postgres:postgres@db:5432/saas",
            METRICS_TOKEN="",
            REFRESH_COOKIE_NAME="rt",
        )
    message = str(exc_info.value)
    for fragment in (
        "JWT_SECRET_CURRENT", "COOKIE_SECURE", "DOCS_ENABLED", "app_runtime", "METRICS_TOKEN", "__Secure-",
    ):
        assert fragment in message, (fragment, message)


def test_t18_non_prod_envs_are_not_subject_to_prod_rules():
    # en dev/test el mismo entorno inseguro es valido (solo prod falla al arrancar)
    for env in ("dev", "test"):
        settings = _make_settings(ENV=env, JWT_SECRET_CURRENT="corto", COOKIE_SECURE=False, DOCS_ENABLED=True,
                                  METRICS_TOKEN="", REFRESH_COOKIE_NAME="rt")
        assert settings.ENV == env


def test_t18_app_does_not_start_in_prod_with_insecure_config():
    """Arranque real en subproceso: importar la app con ENV=prod y secreto corto falla."""
    env = os.environ.copy()
    env.update({
        "ENV": "prod",
        "DATABASE_URL": "postgresql+psycopg://app_runtime:pw@db:5432/saas",
        "REDIS_URL": "redis://redis:6379/0",
        "JWT_SECRET_CURRENT": "demasiado-corto",
        "COOKIE_SECURE": "true",
        "DOCS_ENABLED": "false",
        "APP_ORIGIN": "https://app.example.com",
        "REFRESH_COOKIE_NAME": "__Secure-rt",
        "METRICS_TOKEN": "metrics-token-de-produccion-0123456789",
        "EMAIL_PROVIDER": "console",
        "MIGRATION_DATABASE_URL": "",
        "JWT_SECRET_PREVIOUS": "",
        "SMTP_URL": "",
    })
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bad = subprocess.run(
        [sys.executable, "-c", "import app.main"],
        cwd=backend_dir, env=env, capture_output=True, text=True, timeout=60,
    )
    assert bad.returncode != 0, bad.stdout
    assert "Configuracion invalida para ENV=prod" in bad.stderr
    assert "JWT_SECRET_CURRENT" in bad.stderr

    # con COOKIE_SECURE=false tambien falla
    env_ok_secret = dict(env, JWT_SECRET_CURRENT="x" * 48, COOKIE_SECURE="false")
    bad_cookie = subprocess.run(
        [sys.executable, "-c", "import app.main"],
        cwd=backend_dir, env=env_ok_secret, capture_output=True, text=True, timeout=60,
    )
    assert bad_cookie.returncode != 0, bad_cookie.stdout
    assert "COOKIE_SECURE" in bad_cookie.stderr


def test_t18_secure_prod_config_imports_app():
    env = os.environ.copy()
    env.update({
        "ENV": "prod",
        "DATABASE_URL": "postgresql+psycopg://app_runtime:pw@db:5432/saas",
        "REDIS_URL": "redis://redis:6379/0",
        "JWT_SECRET_CURRENT": "x" * 48,
        "COOKIE_SECURE": "true",
        "DOCS_ENABLED": "false",
        "APP_ORIGIN": "https://app.example.com",
        "APP_HOST": "app.example.com",
        "REFRESH_COOKIE_NAME": "__Secure-rt",
        "METRICS_TOKEN": "metrics-token-de-produccion-0123456789",
        "EMAIL_PROVIDER": "console",
        "MIGRATION_DATABASE_URL": "",
        "JWT_SECRET_PREVIOUS": "",
        "SMTP_URL": "",
        "FORWARDED_ALLOW_IPS": "",
    })
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    good = subprocess.run(
        [sys.executable, "-c", "import app.main; print(app.main.app.docs_url)"],
        cwd=backend_dir, env=env, capture_output=True, text=True, timeout=60,
    )
    assert good.returncode == 0, good.stderr
    # en prod con DOCS_ENABLED=false las rutas de documentacion no existen
    assert good.stdout.strip().splitlines()[-1] == "None"


# ---------------------------------------------------------------------------
# Health, metrics y cookies
# ---------------------------------------------------------------------------

def test_health_live_and_ready_contract(client):
    live = client.get("/health/live")
    assert live.status_code == 200 and live.json() == {"status": "ok"}
    assert "server" not in {k.lower() for k in live.headers}
    assert live.headers["x-content-type-options"] == "nosniff"
    assert live.headers["x-frame-options"] == "DENY"
    assert live.headers["referrer-policy"] == "no-referrer"
    assert live.headers["x-request-id"]

    ready = client.get("/health/ready")
    assert ready.status_code == 200 and ready.json() == {"status": "ok"}
    assert ready.headers["x-request-id"] != ""

    # metodos no permitidos -> 405 problem+json
    post = client.post("/health/live")
    assert post.status_code == 405
    assert post.headers["content-type"].startswith("application/problem+json")
    assert post.json()["code"] == "METHOD_NOT_ALLOWED"


def test_metrics_requires_token_and_exposes_prometheus_text(client):
    # sin token / token incorrecto / esquema incorrecto -> 401 UNAUTHENTICATED
    anon = client.get("/metrics")
    assert anon.status_code == 401
    assert anon.headers["content-type"].startswith("application/problem+json")
    assert anon.json()["code"] == "UNAUTHENTICATED"
    assert "http_requests_total" not in anon.text

    for header in (
        {"Authorization": "Bearer token-incorrecto"},
        {"Authorization": "Bearer "},
        {"Authorization": "Basic dXNlcjpwYXNz"},
        {"Authorization": SETTINGS.METRICS_TOKEN},  # sin prefijo Bearer
        {"X-Metrics-Token": SETTINGS.METRICS_TOKEN},
    ):
        r = client.get("/metrics", headers=header)
        assert r.status_code == 401, (header, r.status_code, r.text[:200])
        assert r.json()["code"] == "UNAUTHENTICATED"

    # genera trafico para que existan series
    assert client.get("/health/live").status_code == 200
    ok = client.get("/metrics", headers=auth(SETTINGS.METRICS_TOKEN))
    assert ok.status_code == 200
    assert ok.headers["content-type"].startswith("text/plain")
    text = ok.text
    for metric in (
        "http_requests_total",
        "http_request_duration_seconds",
        "auth_login_total",
        "auth_refresh_reuse_total",
        "ratelimit_hits_total",
        "authz_denied_total",
        "tenant_isolation_violation_total",
        "db_pool_in_use",
    ):
        assert metric in text, metric
    assert 'route="/health/live"' in text
    assert 'status="200"' in text
    # las metricas no exponen datos de negocio ni secretos
    assert SETTINGS.METRICS_TOKEN not in text
    assert "example.com" not in text
    # ninguna metrica lleva etiquetas de usuario/tenant (solo plantillas de ruta)
    assert 'user_id="' not in text and 'tenant_id="' not in text
    assert "tenant_isolation_violation_total" in text


def test_metrics_rejects_everything_when_token_not_configured(client, monkeypatch):
    monkeypatch.setenv("METRICS_TOKEN", "")
    get_settings.cache_clear()
    try:
        for header in ({}, {"Authorization": "Bearer "}, {"Authorization": "Bearer cualquiera"}):
            r = client.get("/metrics", headers=header)
            assert r.status_code == 401, (header, r.status_code)
            assert r.json()["code"] == "UNAUTHENTICATED"
    finally:
        get_settings.cache_clear()


def test_refresh_cookie_attributes_in_test_env(client):
    # en test COOKIE_SECURE=false: la cookie no lleva Secure pero si HttpOnly/SameSite=strict/Path
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "cookies@example.com", "password": STRONG_PASSWORD,
            "full_name": "Cookies", "tenant_name": "Cookies SA",
        },
    )
    assert resp.status_code == 201, resp.text
    raw = resp.headers["set-cookie"]
    lowered = raw.lower()
    assert raw.startswith("rt=")
    assert "httponly" in lowered
    assert "samesite=strict" in lowered
    assert "path=/api/v1/auth" in lowered
    assert f"max-age={SETTINGS.REFRESH_TTL_DAYS * 24 * 60 * 60}" in lowered
    assert "secure" not in lowered.replace("__secure", "")
    # el body nunca incluye el refresh token
    assert resp.json()["access_token"] not in raw


def test_refresh_cookie_secure_attribute_and_clear_with_prod_settings(monkeypatch):
    monkeypatch.setenv("COOKIE_SECURE", "true")
    monkeypatch.setenv("REFRESH_COOKIE_NAME", "__Secure-rt")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.COOKIE_SECURE is True

        response = Response()
        set_refresh_cookie(response, "token-opaco-de-prueba")
        header = response.headers["set-cookie"]
        lowered = header.lower()
        assert header.startswith("__Secure-rt=token-opaco-de-prueba")
        assert "secure" in lowered
        assert "httponly" in lowered
        assert "samesite=strict" in lowered
        assert "path=/api/v1/auth" in lowered

        cleared = Response()
        clear_refresh_cookie(cleared)
        del_header = cleared.headers["set-cookie"]
        del_lowered = del_header.lower()
        assert del_header.startswith("__Secure-rt=")
        assert "max-age=0" in del_lowered
        assert "path=/api/v1/auth" in del_lowered
        assert "secure" in del_lowered and "httponly" in del_lowered and "samesite=strict" in del_lowered
    finally:
        get_settings.cache_clear()


def test_logout_clears_cookie_and_revokes_refresh(client):
    session = register_ok(client, email="logout@example.com")
    assert session["status"] == "authenticated"
    old_cookie = client.cookies.get("rt")
    assert old_cookie

    # sin CSRF -> 403 y la cookie no se borra ni la sesion se revoca
    no_csrf = client.post("/api/v1/auth/logout")
    assert no_csrf.status_code == 403 and no_csrf.json()["code"] == "CSRF_FAILED"
    assert "set-cookie" not in no_csrf.headers

    # Origin distinto -> 403 CSRF_FAILED
    bad_origin = client.post(
        "/api/v1/auth/logout", headers={"X-Requested-With": "XMLHttpRequest", "Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403 and bad_origin.json()["code"] == "CSRF_FAILED"

    out = client.post(
        "/api/v1/auth/logout", headers={"X-Requested-With": "XMLHttpRequest", "Origin": SETTINGS.APP_ORIGIN},
    )
    assert out.status_code == 204 and out.content == b""
    assert "set-cookie" in out.headers
    cleared = out.headers["set-cookie"].lower()
    assert cleared.startswith("rt=") and "max-age=0" in cleared and "path=/api/v1/auth" in cleared
    assert cleared.count("rt=") >= 1

    # el refresh token previo quedo revocado: reutilizarlo -> 401 REFRESH_INVALID
    replay = client.post(
        "/api/v1/auth/refresh",
        headers={"X-Requested-With": "XMLHttpRequest"},
        cookies={"rt": old_cookie},
    )
    assert replay.status_code == 401 and replay.json()["code"] == "REFRESH_INVALID"
    assert "max-age=0" in replay.headers["set-cookie"].lower()

    # logout sin cookie es idempotente (204) y tambien limpia la cookie
    again = client.post("/api/v1/auth/logout", headers={"X-Requested-With": "XMLHttpRequest"})
    assert again.status_code == 204
    assert "max-age=0" in again.headers["set-cookie"].lower()


def test_docs_and_openapi_disabled_return_404_problem_json(client):
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        r = client.get(path)
        assert r.status_code == 404, (path, r.status_code, r.text[:200])
        assert r.headers["content-type"].startswith("application/problem+json")
        assert r.json()["code"] == "NOT_FOUND"
        assert r.json()["status"] == 404
    assert app.openapi_url is None and app.docs_url is None and app.redoc_url is None
