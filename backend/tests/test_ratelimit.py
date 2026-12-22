"""Rate limiting (Dia 3 sec. 7): T12 (limites y lockout) y T13 (Redis caido)."""
from __future__ import annotations

import time

import pytest
import redis as redis_lib
from starlette.requests import Request

from app import ratelimit, redis_client
from app.config import get_settings
from app.core.helpers import normalize_email
from app.errors import AppError
from app.security import sha256_hex
from tests.conftest import (
    SETTINGS,
    STRONG_PASSWORD,
    auth,
    register,
    register_ok,
    setup_team,
)


def _redis():
    return redis_lib.Redis.from_url(SETTINGS.REDIS_URL)


def _assert_rate_limited(resp, *, limit: int | None = None) -> dict:
    assert resp.status_code == 429, resp.text
    assert resp.headers["content-type"].startswith("application/problem+json")
    body = resp.json()
    assert body["status"] == 429 and body["code"] == "RATE_LIMITED"
    assert body["type"] == "/problems/RATE_LIMITED"
    retry_after = int(resp.headers["retry-after"])
    assert retry_after >= 1
    assert body["meta"]["retry_after"] == retry_after
    assert resp.headers["ratelimit-remaining"] == "0"
    assert int(resp.headers["ratelimit-reset"]) >= int(time.time()) - 1
    if limit is not None:
        assert resp.headers["ratelimit-limit"] == str(limit)
    assert resp.headers["x-request-id"] == body["request_id"]
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["cache-control"] == "no-store"
    return body


def test_t12_login_ip_limit_20_per_minute(client):
    for i in range(20):
        r = client.post(
            "/api/v1/auth/login",
            json={"email": f"nadie{i}@example.com", "password": "WrongPassword-123!"},
        )
        assert r.status_code == 401, (i, r.text)
    limited = client.post(
        "/api/v1/auth/login",
        json={"email": "nadie20@example.com", "password": "WrongPassword-123!"},
    )
    body = _assert_rate_limited(limited, limit=20)
    assert body["title"] == "Demasiadas solicitudes"
    # el limite por IP se agoto en el middleware: la respuesta es 429 y no 401
    assert body["detail"] == "Demasiadas solicitudes. Intenta de nuevo más tarde."


def test_t12_login_email_limit_5_per_minute(client, client_factory, sent_emails):
    owner_client = client
    register_ok(owner_client, email="victima@example.com")
    attacker = client_factory()

    for i in range(5):
        r = attacker.post(
            "/api/v1/auth/login",
            json={"email": "victima@example.com", "password": "WrongPassword-123!"},
        )
        assert r.status_code == 401, (i, r.text)
    # 6.o intento en el mismo minuto, incluso con la password correcta -> 429
    limited = attacker.post(
        "/api/v1/auth/login",
        json={"email": "victima@example.com", "password": STRONG_PASSWORD},
    )
    _assert_rate_limited(limited, limit=5)

    # la clave usa sha256(email), nunca el email en claro
    keys = [k.decode() for k in _redis().scan_iter("rl:*")]
    email_hash = sha256_hex(normalize_email("victima@example.com"))
    assert any(email_hash in k for k in keys)
    assert all("victima@example.com" not in k for k in keys)
    # otro email no esta afectado por el limite de email (si por el de IP, aun con margen)
    other = attacker.post(
        "/api/v1/auth/login",
        json={"email": "otro@example.com", "password": "WrongPassword-123!"},
    )
    assert other.status_code == 401, other.text


def test_t12_lockout_after_10_failures_blocks_even_correct_password(client):
    email = "bloqueado@example.com"
    register_ok(client, email=email)
    email_hash = sha256_hex(normalize_email(email))

    for _ in range(10):
        ratelimit.record_login_failure(email_hash)
    ttl = ratelimit.login_lock_ttl(email_hash)
    assert 800 <= ttl <= 900

    # el bloqueo se evalua antes de verificar credenciales: incluso la password correcta da 429
    locked = client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD})
    body = _assert_rate_limited(locked, limit=10)
    assert body["meta"]["retry_after"] >= 800
    # la misma clave de lock usa el hash del email, no el email
    assert _redis().exists(f"rl:login_lock:{email_hash}") == 1
    # un email desconocido bloqueado responde igual (no revela existencia)
    ghost_hash = sha256_hex("fantasma@example.com")
    for _ in range(10):
        ratelimit.record_login_failure(ghost_hash)
    ghost = client.post(
        "/api/v1/auth/login", json={"email": "fantasma@example.com", "password": STRONG_PASSWORD},
    )
    assert ghost.status_code == 429 and ghost.json()["code"] == "RATE_LIMITED"
    assert ghost.json()["detail"] == body["detail"]

    # al expirar/limpiarse el bloqueo, el login correcto vuelve a funcionar
    ratelimit.clear_login_failures(email_hash)
    ok = client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD})
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "authenticated"


def test_t12_register_ip_limit_5_per_hour(client):
    for i in range(5):
        r = register(
            client, email=f"reg{i}@example.com", tenant_name=f"Empresa {i}", full_name=f"User {i}",
        )
        assert r.status_code == 201, (i, r.text)
    limited = register(client, email="reg5@example.com", tenant_name="Empresa 5", full_name="User 5")
    _assert_rate_limited(limited, limit=5)
    assert 1 <= int(limited.headers["retry-after"]) <= 3600
    # la ventana es de 1 hora
    keys = [k.decode() for k in _redis().scan_iter("rl:register:ip:*")]
    assert len(keys) == 1


def test_invitation_public_endpoints_10_per_minute(client):
    for i in range(10):
        r = client.get("/api/v1/invitations/preview", params={"token": f"basura-{i}"})
        assert r.status_code == 404, (i, r.text)
        assert r.json()["code"] == "INVITATION_INVALID"
    limited = client.get("/api/v1/invitations/preview", params={"token": "basura-10"})
    _assert_rate_limited(limited, limit=10)
    # accept comparte el mismo ambito por IP
    accept = client.post(
        "/api/v1/invitations/accept",
        json={"token": "basura", "password": STRONG_PASSWORD, "full_name": "X"},
    )
    _assert_rate_limited(accept, limit=10)


def test_refresh_ip_limit_30_per_minute(client):
    headers = {"X-Requested-With": "XMLHttpRequest"}
    for i in range(30):
        r = client.post("/api/v1/auth/refresh", headers=headers)
        assert r.status_code == 401, (i, r.text)
        assert r.json()["code"] == "REFRESH_INVALID"
    limited = client.post("/api/v1/auth/refresh", headers=headers)
    _assert_rate_limited(limited, limit=30)


def test_anonymous_rest_routes_60_per_minute(client):
    for i in range(60):
        r = client.get("/api/v1/projects")
        assert r.status_code == 401, (i, r.text)
        assert r.json()["code"] == "UNAUTHENTICATED"
    limited = client.get("/api/v1/projects")
    _assert_rate_limited(limited, limit=60)


def test_health_endpoints_excluded_from_rate_limit(client):
    for _ in range(70):
        r = client.get("/health/live")
        assert r.status_code == 200 and r.json() == {"status": "ok"}
    for _ in range(5):
        r = client.get("/health/ready")
        assert r.status_code == 200 and r.json() == {"status": "ok"}
    keys = [k.decode() for k in _redis().scan_iter("rl:*")]
    assert all("health" not in k for k in keys)
    assert keys == []


def test_authenticated_general_user_limit_120_per_minute(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])
    for i in range(120):
        r = owner["client"].get("/api/v1/projects", headers=h)
        assert r.status_code == 200, (i, r.status_code, r.text[:200])
    limited = owner["client"].get("/api/v1/projects", headers=h)
    _assert_rate_limited(limited, limit=120)
    window = int(time.time()) // 60
    r = _redis()
    assert r.exists(f"rl:api:user:{owner['user']['id']}:{window}") == 1
    assert int(r.get(f"rl:api:user:{owner['user']['id']}:{window}")) == 121


def test_authenticated_write_limit_60_per_minute_and_reads_still_work(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])
    for i in range(60):
        r = owner["client"].post("/api/v1/projects", json={"name": f"Proyecto {i}"}, headers=h)
        assert r.status_code == 201, (i, r.status_code, r.text[:200])
    limited = owner["client"].post("/api/v1/projects", json={"name": "Proyecto 61"}, headers=h)
    _assert_rate_limited(limited, limit=60)
    # el limite de escritura no afecta lecturas
    listing = owner["client"].get("/api/v1/projects?limit=100", headers=h)
    assert listing.status_code == 200 and listing.json()["total"] == 60


def test_authenticated_tenant_limit_600_per_minute_via_seed(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    window = int(time.time()) // 60
    key = f"rl:api:tenant:{tenant['id']}:{window}"
    _redis().set(key, 600)
    r = owner["client"].get("/api/v1/projects", headers=auth(owner["token"]))
    _assert_rate_limited(r, limit=600)


def test_write_limit_seeded_keys_return_retry_after(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    window = int(time.time()) // 60
    _redis().set(f"rl:write:user:{owner['user']['id']}:{window}", 60)
    r = owner["client"].post(
        "/api/v1/projects", json={"name": "No deberia crearse"}, headers=auth(owner["token"]),
    )
    _assert_rate_limited(r, limit=60)
    total = owner["client"].get("/api/v1/projects", headers=auth(owner["token"])).json()["total"]
    assert total == 0


def test_invitations_user_20_per_hour(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])
    for i in range(20):
        r = owner["client"].post(
            "/api/v1/invitations", json={"email": f"inv{i}@example.com", "role": "viewer"}, headers=h,
        )
        assert r.status_code == 201, (i, r.status_code, r.text[:200])
    limited = owner["client"].post(
        "/api/v1/invitations", json={"email": "inv20@example.com", "role": "viewer"}, headers=h,
    )
    _assert_rate_limited(limited, limit=20)
    assert 1 <= int(limited.headers["retry-after"]) <= 3600
    assert len(sent_emails.sent) == 20  # la solicitud rechazada no encola email
    # una invitacion existente sigue pudiendo listarse (lectura no afectada)
    assert owner["client"].get("/api/v1/invitations", headers=h).status_code == 200


def test_invitations_tenant_100_per_day(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=("admin",))
    owner, admin = team["owner"], team["admin"]
    window = int(time.time()) // 86400
    _redis().set(f"rl:invitations:tenant:{tenant['id']}:{window}", 100)
    baseline = len(sent_emails.sent)  # invitacion previa de setup_team
    r = admin["client"].post(
        "/api/v1/invitations", json={"email": "tenant.limit@example.com", "role": "viewer"},
        headers=auth(admin["token"]),
    )
    _assert_rate_limited(r, limit=100)
    # el usuario admin no alcanzo su cupo de 20/h (solo 1 intento) y no se encolo email
    assert len(sent_emails.sent) == baseline
    # el owner del mismo tenant tambien queda limitado por el cupo del tenant
    r2 = owner["client"].post(
        "/api/v1/invitations", json={"email": "tenant.limit2@example.com", "role": "viewer"},
        headers=auth(owner["token"]),
    )
    _assert_rate_limited(r2, limit=100)
    assert len(sent_emails.sent) == baseline


def _multi_tenant_user(client, client_factory, sent_emails):
    """Usuario con membership activa en dos tenants (Acme y Beta)."""
    team, acme = setup_team(client, client_factory, sent_emails, roles=())
    beta_client = client_factory()
    beta_owner = register_ok(beta_client, email="beta@example.com", full_name="Beta", tenant_name="Beta")

    # el owner de Acme invita al owner de Beta como viewer
    inv = team["owner"]["client"].post(
        "/api/v1/invitations", json={"email": "beta@example.com", "role": "viewer"},
        headers=auth(team["owner"]["token"]),
    )
    assert inv.status_code == 201, inv.text
    from tests.conftest import token_from_accept_url

    token = token_from_accept_url(sent_emails.sent[-1]["accept_url"])
    accept_client = client_factory()
    accepted = accept_client.post(
        "/api/v1/invitations/accept", json={"token": token, "password": STRONG_PASSWORD},
    )
    assert accepted.status_code == 200, accepted.text
    return team, acme, beta_owner["tenant"], accepted.json(), accept_client


def test_select_tenant_10_per_minute(client, client_factory, sent_emails):
    team, acme, beta, _session, _ac = _multi_tenant_user(client, client_factory, sent_emails)
    login = client_factory().post(
        "/api/v1/auth/login", json={"email": "beta@example.com", "password": STRONG_PASSWORD},
    )
    assert login.status_code == 200, login.text
    sel = login.json()
    assert sel["status"] == "tenant_selection_required"
    assert {t["id"] for t in sel["tenants"]} == {acme["id"], beta["id"]}
    sel_client = client_factory()
    h = auth(sel["selection_token"])
    for i in range(10):
        r = sel_client.post("/api/v1/auth/select-tenant", json={"tenant_id": acme["id"]}, headers=h)
        assert r.status_code == 200, (i, r.status_code, r.text[:200])
        assert r.json()["tenant"]["id"] == acme["id"] and r.json()["role"] == "viewer"
    limited = sel_client.post("/api/v1/auth/select-tenant", json={"tenant_id": acme["id"]}, headers=h)
    _assert_rate_limited(limited, limit=10)
    _ = team


def test_switch_tenant_10_per_minute(client, client_factory, sent_emails):
    _team, acme, _beta, accepted, accept_client = _multi_tenant_user(client, client_factory, sent_emails)
    h = auth(accepted["access_token"])
    for i in range(10):
        r = accept_client.post("/api/v1/auth/switch-tenant", json={"tenant_id": acme["id"]}, headers=h)
        assert r.status_code == 200, (i, r.status_code, r.text[:200])
    limited = accept_client.post("/api/v1/auth/switch-tenant", json={"tenant_id": acme["id"]}, headers=h)
    _assert_rate_limited(limited, limit=10)


def test_change_password_10_per_minute(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])
    for i in range(10):
        r = owner["client"].post(
            "/api/v1/auth/change-password",
            json={"current_password": "Password-Mala-123!", "new_password": "Nueva-Contraseña-Segura-1!"},
            headers=h,
        )
        assert r.status_code == 401, (i, r.status_code, r.text[:200])
        assert r.json()["code"] == "INVALID_CREDENTIALS"
    limited = owner["client"].post(
        "/api/v1/auth/change-password",
        json={"current_password": STRONG_PASSWORD, "new_password": "Nueva-Contraseña-Segura-1!"},
        headers=h,
    )
    _assert_rate_limited(limited, limit=10)
    # la password original sigue funcionando
    assert client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD},
    ).status_code == 200


def test_fixed_window_unit_and_fail_open_fail_closed_without_redis(monkeypatch):
    now = int(time.time())
    window = now // 60
    first = ratelimit.check_limit("unit", "abc", 2, 60)
    second = ratelimit.check_limit("unit", "abc", 2, 60)
    third = ratelimit.check_limit("unit", "abc", 2, 60)
    assert [first.allowed, second.allowed, third.allowed] == [True, True, False]
    assert (first.remaining, second.remaining, third.remaining) == (1, 0, 0)
    assert first.headers()["RateLimit-Limit"] == "2"
    assert "Retry-After" not in first.headers()
    assert "Retry-After" in third.headers()
    assert _redis().exists(f"rl:unit:abc:{window}") == 1
    assert _redis().ttl(f"rl:unit:abc:{window}") in (59, 60, 61)
    _ = window

    # con limites ya agotados, enforce lanza AppError 429 con cabeceras y meta
    with pytest.raises(AppError) as exc_info:
        ratelimit.enforce("unit", "abc", 2, 60)
    exc = exc_info.value
    assert exc.status == 429 and exc.code == "RATE_LIMITED"
    assert exc.headers["Retry-After"] == str(third.retry_after)
    assert exc.meta == {"retry_after": third.retry_after}

    # Redis caido: fail-open devuelve None; fail-closed lanza 503 con Retry-After
    def boom():
        raise redis_lib.ConnectionError("redis down")

    monkeypatch.setattr(redis_client, "get_redis", boom)
    assert ratelimit.enforce("api:user", "x", 120, 60, fail_closed=False) is None
    with pytest.raises(AppError) as closed:
        ratelimit.enforce("login:email", "x", 5, 60, fail_closed=True)
    assert closed.value.status == 503 and closed.value.code == "SERVICE_UNAVAILABLE"
    assert closed.value.headers == {"Retry-After": "1"}
    with pytest.raises(ratelimit.RateLimitBackendDown):
        ratelimit.check_limit("login:email", "x", 5, 60)


def test_forwarded_for_trusted_only_when_configured(monkeypatch):
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/",
        "scheme": "http",
        "query_string": b"",
        "server": ("localhost", 80),
        "client": ("10.0.0.5", 1234),
        "headers": [(b"x-forwarded-for", b"203.0.113.7, 10.0.0.1")],
    })
    from app.middleware import _resolve_client_ip

    def resolve_with(value: str | None) -> str:
        if value is None:
            monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
        else:
            monkeypatch.setenv("FORWARDED_ALLOW_IPS", value)
        get_settings.cache_clear()
        try:
            return _resolve_client_ip(request)
        finally:
            get_settings.cache_clear()

    assert resolve_with(None) == "10.0.0.5"  # sin config, se ignora XFF
    assert resolve_with("*") == "203.0.113.7"
    assert resolve_with("10.0.0.5") == "203.0.113.7"  # peer confiable
    assert resolve_with("10.0.0.9") == "10.0.0.5"  # peer no confiable -> socket
    get_settings.cache_clear()


def test_t13_redis_down_login_register_503_projects_200(client, client_factory, sent_emails, monkeypatch):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])
    # sesion valida obtenida con Redis arriba
    assert owner["client"].get("/api/v1/projects", headers=h).status_code == 200

    events: list[str] = []

    class SpyLog:
        def __getattr__(self, level):
            def _record(event, **kwargs):
                if level in ("warning", "error"):
                    events.append(event)

            return _record

    from app import middleware as middleware_module

    monkeypatch.setattr(ratelimit, "log", SpyLog())
    monkeypatch.setattr(middleware_module, "log", SpyLog())

    def boom():
        raise redis_lib.ConnectionError("redis caido en test")

    monkeypatch.setattr(redis_client, "get_redis", boom)

    # auth -> fail-closed 503 con Retry-After y sin detalles internos
    anon = client_factory()
    for path, body in (
        ("/api/v1/auth/login", {"email": "owner@example.com", "password": STRONG_PASSWORD}),
        ("/api/v1/auth/register", {
            "email": "nuevo@example.com", "password": STRONG_PASSWORD, "full_name": "Nuevo", "tenant_name": "Nueva",
        }),
    ):
        r = anon.post(path, json=body)
        assert r.status_code == 503, (path, r.status_code, r.text)
        data = r.json()
        assert data["code"] == "SERVICE_UNAVAILABLE" and r.headers["retry-after"] == "1"
        assert r.headers["content-type"].startswith("application/problem+json")
        assert "redis" not in r.text.lower() and "caido" not in r.text.lower()

    refresh = anon.post("/api/v1/auth/refresh", headers={"X-Requested-With": "XMLHttpRequest"})
    assert refresh.status_code == 503 and refresh.json()["code"] == "SERVICE_UNAVAILABLE"
    preview = anon.get("/api/v1/invitations/preview", params={"token": "x"})
    assert preview.status_code == 503

    # rutas autenticadas: fail-open -> siguen funcionando
    listing = owner["client"].get("/api/v1/projects", headers=h)
    assert listing.status_code == 200, listing.text
    created = owner["client"].post("/api/v1/projects", json={"name": "Sin Redis"}, headers=h)
    assert created.status_code == 201, created.text
    # GET anonimo a una ruta no-auth: fail-open y luego 401 (no 503)
    assert anon.get("/api/v1/projects").status_code == 401

    # /health/live responde; /health/ready -> 503 sin detalles
    assert client.get("/health/live").json() == {"status": "ok"}
    ready = client.get("/health/ready")
    assert ready.status_code == 503
    assert ready.json()["code"] == "SERVICE_UNAVAILABLE"
    assert "redis" not in ready.text.lower() and "postgres" not in ready.text.lower()

    # /metrics sigue disponible (no depende de Redis)
    assert client.get("/metrics").status_code == 401
    metrics = client.get("/metrics", headers=auth(SETTINGS.METRICS_TOKEN))
    assert metrics.status_code == 200
    assert "http_requests_total" in metrics.text

    # se registro ratelimit.backend_down (alerta) en middleware y en auth
    assert events.count("ratelimit.backend_down") >= 3
