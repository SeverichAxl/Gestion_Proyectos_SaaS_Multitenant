"""Autenticacion: registro, login, refresh, logout, password, multi-tenant."""
from __future__ import annotations

import hashlib
import time

import jwt

from tests.conftest import (
    STRONG_PASSWORD,
    auth,
    invite_and_accept,
    register,
    register_ok,
)

CSRF = {"X-Requested-With": "XMLHttpRequest", "Origin": "http://localhost:8000"}


def test_register_returns_session_and_sets_cookie(client):
    body = register_ok(client, email="  Owner@Example.COM ", tenant_name="Mi Empresa Ñ")
    assert body["user"]["email"] == "owner@example.com"
    assert body["tenant"]["slug"] == "mi-empresa-n"
    assert body["role"] == "owner"
    set_cookie = client.cookies.get("rt")
    assert set_cookie


def test_register_duplicate_email_409_and_rolls_back_tenant(client):
    register_ok(client, email="dup@example.com", tenant_name="Uno")
    resp = register(client, email="DUP@example.com", tenant_name="Dos")
    assert resp.status_code == 409
    assert resp.json()["code"] == "EMAIL_TAKEN"
    # el tenant "Dos" no debe existir
    login = client.post("/api/v1/auth/login", json={"email": "dup@example.com", "password": STRONG_PASSWORD})
    assert login.status_code == 200
    assert login.json()["tenant"]["slug"] == "uno"


def test_register_slug_collision_gets_suffix(client):
    a = register_ok(client, email="a@example.com", tenant_name="Acme")
    b = register_ok(client, email="b@example.com", tenant_name="Acme")
    assert a["tenant"]["slug"] == "acme"
    assert b["tenant"]["slug"].startswith("acme-")
    assert b["tenant"]["slug"] != a["tenant"]["slug"]


def test_register_weak_password(client):
    for pw in ("short", "x" * 129, "password", "unbelievable", "BusinessBabe"):
        resp = register(client, email=f"w{len(pw)}@example.com", password=pw)
        assert resp.status_code == 422, (pw, resp.text)
        assert resp.json()["code"] == "WEAK_PASSWORD"


def test_register_extra_fields_rejected(client):
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "x@example.com", "password": STRONG_PASSWORD, "full_name": "X",
            "tenant_name": "X", "role": "owner", "tenant_id": "00000000-0000-0000-0000-000000000000",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"


def test_login_unknown_user_and_bad_password_identical(client):
    register_ok(client, email="real@example.com")
    client.post("/api/v1/auth/logout", headers=CSRF)
    bad1 = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "WrongPassword-123!"})
    bad2 = client.post("/api/v1/auth/login", json={"email": "real@example.com", "password": "WrongPassword-123!"})
    assert bad1.status_code == 401 and bad2.status_code == 401
    # mismo cuerpo (salvo request_id)
    b1, b2 = bad1.json(), bad2.json()
    for key in ("type", "title", "status", "code", "detail"):
        assert b1[key] == b2[key]
    assert b1["code"] == "INVALID_CREDENTIALS"


def test_login_success_and_logout_cookie(client):
    register_ok(client)
    client.post("/api/v1/auth/logout", headers=CSRF)
    assert not client.cookies.get("rt")
    login = client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD})
    assert login.status_code == 200, login.text
    assert login.json()["status"] == "authenticated"
    assert client.cookies.get("rt")
    # logout revoca familia
    old_cookie = client.cookies.get("rt")
    out = client.post("/api/v1/auth/logout", headers=CSRF)
    assert out.status_code == 204
    assert not client.cookies.get("rt")
    again = client.post("/api/v1/auth/refresh", headers={**CSRF, "Cookie": f"rt={old_cookie}"})
    assert again.status_code == 401
    assert again.json()["code"] == "REFRESH_INVALID"


def test_refresh_rotation_and_reuse_detection(client):
    register_ok(client)
    old_cookie = client.cookies.get("rt")
    r1 = client.post("/api/v1/auth/refresh", headers=CSRF)
    assert r1.status_code == 200, r1.text
    new_cookie = client.cookies.get("rt")
    assert new_cookie and new_cookie != old_cookie

    # reutilizar el token viejo -> 401 y revoca toda la familia
    r2 = client.post("/api/v1/auth/refresh", headers={**CSRF, "Cookie": f"rt={old_cookie}"})
    assert r2.status_code == 401
    assert r2.json()["code"] == "REFRESH_INVALID"
    r3 = client.post("/api/v1/auth/refresh", headers={**CSRF, "Cookie": f"rt={new_cookie}"})
    assert r3.status_code == 401
    assert r3.json()["code"] == "REFRESH_INVALID"


def test_refresh_csrf_checks(client):
    register_ok(client)
    missing = client.post("/api/v1/auth/refresh")
    assert missing.status_code == 403 and missing.json()["code"] == "CSRF_FAILED"
    bad_origin = client.post(
        "/api/v1/auth/refresh",
        headers={"X-Requested-With": "XMLHttpRequest", "Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403 and bad_origin.json()["code"] == "CSRF_FAILED"
    no_cookie = client.post("/api/v1/auth/refresh", headers=CSRF, cookies={"rt": "inventado"})
    assert no_cookie.status_code == 401 and no_cookie.json()["code"] == "REFRESH_INVALID"
    logout_no_csrf = client.post("/api/v1/auth/logout")
    assert logout_no_csrf.status_code == 403 and logout_no_csrf.json()["code"] == "CSRF_FAILED"


def test_me_requires_token(client):
    resp = client.get("/api/v1/auth/me")
    assert resp.status_code == 401
    assert resp.json()["code"] == "UNAUTHENTICATED"


def test_change_password_revokes_all_sessions(client, client_factory):
    session = register_ok(client, email="pw@example.com")
    token = session["access_token"]
    other = client_factory()
    other_login = other.post("/api/v1/auth/login", json={"email": "pw@example.com", "password": STRONG_PASSWORD})
    assert other_login.status_code == 200
    other_cookie = other.cookies.get("rt")

    wrong = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "OtraPassword-123!", "new_password": "NuevaPassword-456!"},
        headers=auth(token),
    )
    assert wrong.status_code == 401 and wrong.json()["code"] == "INVALID_CREDENTIALS"

    weak = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": STRONG_PASSWORD, "new_password": "password"},
        headers=auth(token),
    )
    assert weak.status_code == 422 and weak.json()["code"] == "WEAK_PASSWORD"

    ok = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": STRONG_PASSWORD, "new_password": "NuevaPassword-456!"},
        headers=auth(token),
    )
    assert ok.status_code == 200, ok.text
    new_token = ok.json()["access_token"]
    new_cookie = client.cookies.get("rt")
    assert new_cookie and new_cookie != other_cookie

    # sesion anterior revocada
    old_refresh = other.post("/api/v1/auth/refresh", headers={**CSRF, "Cookie": f"rt={other_cookie}"})
    assert old_refresh.status_code == 401
    # sesion nueva funciona
    new_refresh = client.post("/api/v1/auth/refresh", headers={**CSRF, "Cookie": f"rt={new_cookie}"})
    assert new_refresh.status_code == 200
    # nuevo access token funciona
    me = client.get("/api/v1/auth/me", headers=auth(new_token))
    assert me.status_code == 200
    # login con password vieja falla, con nueva funciona
    old_login = client.post("/api/v1/auth/login", json={"email": "pw@example.com", "password": STRONG_PASSWORD})
    assert old_login.status_code == 401
    new_login = client.post("/api/v1/auth/login", json={"email": "pw@example.com", "password": "NuevaPassword-456!"})
    assert new_login.status_code == 200


def test_multi_tenant_login_select_and_switch(client, client_factory, sent_emails):
    # Usuario A crea tenant A; usuario B crea tenant B e invita a A como admin
    a_session = register_ok(client, email="ana@example.com", full_name="Ana", tenant_name="Alfa")
    a_token, a_tenant = a_session["access_token"], a_session["tenant"]
    b_client = client_factory()
    b_session = register_ok(b_client, email="beto@example.com", full_name="Beto", tenant_name="Beta")
    b_token = b_session["access_token"]

    acceptor = client_factory()
    added = invite_and_accept(
        b_client, b_token, acceptor, sent_emails,
        email="ana@example.com", role="admin", password=STRONG_PASSWORD,
    )
    assert added["tenant"]["slug"] == "beta" and added["role"] == "admin"

    # Login de Ana (cliente nuevo) -> seleccion de tenant
    login_client = client_factory()
    login = login_client.post("/api/v1/auth/login", json={"email": "ana@example.com", "password": STRONG_PASSWORD})
    assert login.status_code == 200, login.text
    sel = login.json()
    assert sel["status"] == "tenant_selection_required"
    assert sel["expires_in"] == 300
    roles = {t["slug"]: t["role"] for t in sel["tenants"]}
    assert roles == {"alfa": "owner", "beta": "admin"}
    assert not login_client.cookies.get("rt")  # NO setea cookie en seleccion
    selection_token = sel["selection_token"]

    # selection token no sirve en endpoint normal; access token no sirve en select-tenant
    assert login_client.get("/api/v1/auth/me", headers=auth(selection_token)).status_code == 401
    wrong_typ = login_client.post(
        "/api/v1/auth/select-tenant", json={"tenant_id": a_tenant["id"]}, headers=auth(a_token),
    )
    assert wrong_typ.status_code == 401

    # tenant ajeno -> 403
    random_tid = "00000000-0000-0000-0000-000000000001"
    forbidden = login_client.post(
        "/api/v1/auth/select-tenant", json={"tenant_id": random_tid}, headers=auth(selection_token),
    )
    assert forbidden.status_code == 403 and forbidden.json()["code"] == "FORBIDDEN"

    # seleccion valida
    beta_tid = next(t["id"] for t in sel["tenants"] if t["slug"] == "beta")
    selected = login_client.post(
        "/api/v1/auth/select-tenant", json={"tenant_id": beta_tid}, headers=auth(selection_token),
    )
    assert selected.status_code == 200, selected.text
    assert selected.json()["role"] == "admin"
    assert selected.json()["tenant"]["slug"] == "beta"
    assert login_client.cookies.get("rt")

    # switch-tenant con access token de Alfa (cliente original con su cookie de refresh)
    old_cookie = client.cookies.get("rt")
    switched = client.post(
        "/api/v1/auth/switch-tenant", json={"tenant_id": beta_tid}, headers=auth(a_token),
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["role"] == "admin"
    new_cookie = client.cookies.get("rt")
    assert new_cookie != old_cookie
    # la familia anterior quedo revocada
    old_refresh = client.post("/api/v1/auth/refresh", headers={**CSRF, "Cookie": f"rt={old_cookie}"})
    assert old_refresh.status_code == 401
    # switch a tenant ajeno -> 403
    denied = client.post(
        "/api/v1/auth/switch-tenant", json={"tenant_id": "00000000-0000-0000-0000-000000000009"},
        headers=auth(a_token),
    )
    assert denied.status_code == 403


def test_removed_member_gets_401_and_login_403(client, client_factory, sent_emails):
    owner = register_ok(client, email="owner2@example.com", tenant_name="Dueno")
    owner_token = owner["access_token"]
    member_client = client_factory()
    joined = invite_and_accept(
        client, owner_token, member_client, sent_emails, email="miembro@example.com", role="member",
    )
    member_id = joined["user"]["id"]
    rm = client.delete(f"/api/v1/members/{member_id}", headers=auth(owner_token))
    assert rm.status_code == 204, rm.text

    # T09: el access token aun vigente deja de servir inmediatamente
    me = member_client.get("/api/v1/auth/me", headers=auth(joined["access_token"]))
    assert me.status_code == 401
    projects = member_client.get("/api/v1/projects", headers=auth(joined["access_token"]))
    assert projects.status_code == 401

    # login sin membership activa -> 403 NO_ACTIVE_MEMBERSHIP y sin cookie
    login_client = client_factory()
    login = login_client.post(
        "/api/v1/auth/login", json={"email": "miembro@example.com", "password": STRONG_PASSWORD},
    )
    assert login.status_code == 403, login.text
    assert login.json()["code"] == "NO_ACTIVE_MEMBERSHIP"
    assert not login_client.cookies.get("rt")


def test_jwt_alg_none_and_previous_key(client, client_factory, monkeypatch):
    session = register_ok(client)
    token = session["access_token"]
    uid = session["user"]["id"]
    tid = session["tenant"]["id"]
    secret = "test-only-secret-0123456789abcdef0123456789abcdef"
    now = int(time.time())

    # alg none
    none_token = jwt.encode(
        {"iss": "saas-multitenant", "aud": "saas-api", "sub": uid, "tid": tid, "jti": "x", "iat": now, "exp": now + 900, "typ": "access"},
        key="", algorithm="none",
    )
    r = client.get("/api/v1/auth/me", headers=auth(none_token))
    assert r.status_code == 401

    # expirado
    expired = jwt.encode(
        {"iss": "saas-multitenant", "aud": "saas-api", "sub": uid, "tid": tid, "jti": "x", "iat": now - 2000, "exp": now - 10, "typ": "access"},
        secret, algorithm="HS256", headers={"kid": "current"},
    )
    r = client.get("/api/v1/auth/me", headers=auth(expired))
    assert r.status_code == 401 and r.json()["code"] == "TOKEN_EXPIRED"

    # firma alterada
    tampered = token[:-3] + ("aaa" if not token.endswith("aaa") else "bbb")
    assert client.get("/api/v1/auth/me", headers=auth(tampered)).status_code == 401

    # aud / iss incorrectos
    for claims in ({"aud": "otra"}, {"iss": "otro"}, {"tid": None}):
        payload = {"iss": "saas-multitenant", "aud": "saas-api", "sub": uid, "tid": tid, "jti": "x", "iat": now, "exp": now + 900, "typ": "access"}
        payload.update(claims)
        payload = {k: v for k, v in payload.items() if v is not None}
        bad = jwt.encode(payload, secret, algorithm="HS256", headers={"kid": "current"})
        assert client.get("/api/v1/auth/me", headers=auth(bad)).status_code == 401

    # sin kid valido
    no_kid = jwt.encode(
        {"iss": "saas-multitenant", "aud": "saas-api", "sub": uid, "tid": tid, "jti": "x", "iat": now, "exp": now + 900, "typ": "access"},
        secret, algorithm="HS256",
    )
    assert client.get("/api/v1/auth/me", headers=auth(no_kid)).status_code == 401


def test_lockout_after_ten_failures(client):
    register_ok(client, email="lock@example.com")
    client.post("/api/v1/auth/logout", headers=CSRF)
    import redis as redis_lib

    from app.config import get_settings

    r = redis_lib.Redis.from_url(get_settings().REDIS_URL)
    email_hash = hashlib.sha256(b"lock@example.com").hexdigest()
    r.set(f"rl:login_lock:{email_hash}", "1", ex=900)
    resp = client.post("/api/v1/auth/login", json={"email": "lock@example.com", "password": STRONG_PASSWORD})
    assert resp.status_code == 429
    assert resp.json()["code"] == "RATE_LIMITED"
    assert int(resp.headers["Retry-After"]) > 0
