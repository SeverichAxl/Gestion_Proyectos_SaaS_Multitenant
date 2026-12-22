"""Tenant (/tenant) y miembros (/members): contrato, validacion, efectos inmediatos y auditoria."""
from __future__ import annotations

import uuid

import psycopg

from tests.conftest import (
    SETTINGS,
    STRONG_PASSWORD,
    auth,
    login_ok,
    register_ok,
    setup_team,
)

_CSRF = {"X-Requested-With": "XMLHttpRequest"}


def _migration_conn():
    url = SETTINGS.MIGRATION_DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    return psycopg.connect(url, autocommit=True)


def test_tenant_shape_slug_and_patch(client, client_factory):
    first = client_factory()
    session = register_ok(first, email="tenant1@example.com", tenant_name="  Acme Corp  ")
    tenant = session["tenant"]
    h = auth(session["access_token"])

    assert tenant["name"] == "Acme Corp" and tenant["slug"] == "acme-corp"
    got = first.get("/api/v1/tenant", headers=h)
    assert got.status_code == 200, got.text
    body = got.json()
    assert set(body) == {"id", "name", "slug", "plan", "status", "created_at"}
    assert body["id"] == tenant["id"] and body["plan"] == "free" and body["status"] == "active"
    assert body["created_at"].endswith("Z")

    # mismo nombre -> slug distinto con sufijo
    second = client_factory()
    other = register_ok(second, email="tenant2@example.com", tenant_name="Acme Corp")
    assert other["tenant"]["slug"] != "acme-corp"
    assert other["tenant"]["slug"].startswith("acme-corp-")

    # PATCH: strip de espacios y auditoria con changes old/new
    patched = first.patch("/api/v1/tenant", json={"name": "  Nuevo Nombre  "}, headers=h)
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "Nuevo Nombre" and patched.json()["slug"] == "acme-corp"
    audit = first.get("/api/v1/audit-log?entity_type=tenant&action=update", headers=h).json()
    assert audit["total"] == 1
    entry = audit["items"][0]
    assert entry["entity_id"] == tenant["id"] and entry["actor_user_id"] == session["user"]["id"]
    assert entry["changes"] == {"name": {"old": "Acme Corp", "new": "Nuevo Nombre"}}
    assert entry["ip_address"] == "testclient"

    # PATCH con el mismo nombre no genera auditoria
    same = first.patch("/api/v1/tenant", json={"name": "Nuevo Nombre"}, headers=h)
    assert same.status_code == 200
    audit = first.get("/api/v1/audit-log?entity_type=tenant&action=update", headers=h).json()
    assert audit["total"] == 1

    # validaciones: vacio, solo espacios, demasiado largo, extra, sin body
    for payload in (
        {"name": ""}, {"name": "   "}, {"name": "x" * 151}, {"name": "Ok", "slug": "otro"},
        {"name": "Ok", "tenant_id": tenant["id"]}, {"name": None}, {},
    ):
        r = first.patch("/api/v1/tenant", json=payload, headers=h)
        assert r.status_code == 422, (payload, r.text)
    assert first.patch("/api/v1/tenant", json={"name": "x" * 150}, headers=h).status_code == 200

    # el otro tenant no se ve afectado
    assert second.get("/api/v1/tenant", headers=auth(other["access_token"])).json()["name"] == "Acme Corp"


def test_tenant_suspended_blocks_everything_and_refresh(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=("admin",))
    owner = team["owner"]
    h = auth(owner["token"])
    assert owner["client"].get("/api/v1/tenant", headers=h).status_code == 200

    with _migration_conn() as conn:
        conn.execute("UPDATE tenants SET status = 'suspended' WHERE id = %s", (tenant["id"],))

    # SEC-AZ-14: tenant no activo -> 403 TENANT_INACTIVE en todo (incluso /auth/me)
    for method, path, body in (
        ("GET", "/api/v1/tenant", None),
        ("GET", "/api/v1/projects", None),
        ("GET", "/api/v1/members", None),
        ("GET", "/api/v1/audit-log", None),
        ("GET", "/api/v1/auth/me", None),
        ("POST", "/api/v1/projects", {"name": "No"}),
    ):
        r = owner["client"].request(method, path, json=body, headers=h)
        assert r.status_code == 403, (method, path, r.status_code, r.text)
        data = r.json()
        assert data["code"] == "TENANT_INACTIVE", (path, data)
        assert r.headers["content-type"].startswith("application/problem+json")

    # refresh: 403 TENANT_INACTIVE y borra la cookie
    refreshed = owner["client"].post("/api/v1/auth/refresh", headers=_CSRF)
    assert refreshed.status_code == 403 and refreshed.json()["code"] == "TENANT_INACTIVE"
    assert "set-cookie" in refreshed.headers and "max-age=0" in refreshed.headers["set-cookie"].lower()

    # login: el tenant inactivo no cuenta como membership activa
    login = client_factory().post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD},
    )
    assert login.status_code == 403 and login.json()["code"] == "NO_ACTIVE_MEMBERSHIP"
    assert "set-cookie" not in login.headers

    # al reactivarse, el access token (stateless) vuelve a servir; el refresh revocado ya no
    with _migration_conn() as conn:
        conn.execute("UPDATE tenants SET status = 'active' WHERE id = %s", (tenant["id"],))
    assert owner["client"].get("/api/v1/tenant", headers=h).status_code == 200
    assert owner["client"].post("/api/v1/auth/refresh", headers=_CSRF).status_code == 401


def test_tenant_delete_flow(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=("admin",))
    owner, admin = team["owner"], team["admin"]
    owner_h = auth(owner["token"])
    slug = tenant["slug"]

    # admin no tiene tenant:delete (solo owner)
    r = admin["client"].request("DELETE", "/api/v1/tenant", json={"confirm_slug": slug}, headers=auth(admin["token"]))
    assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN"

    # confirmacion incorrecta -> 422 CONFIRMATION_MISMATCH (sin cerrar nada)
    wrong = owner["client"].request(
        "DELETE", "/api/v1/tenant", json={"confirm_slug": "otro-slug"}, headers=owner_h,
    )
    assert wrong.status_code == 422 and wrong.json()["code"] == "CONFIRMATION_MISMATCH"
    assert owner["client"].get("/api/v1/tenant", headers=owner_h).json()["status"] == "active"

    # body invalido
    for payload in ({}, {"confirm_slug": ""}, {"confirm_slug": "x" * 61}, {"confirm_slug": slug, "extra": 1}):
        r = owner["client"].request("DELETE", "/api/v1/tenant", json=payload, headers=owner_h)
        assert r.status_code == 422, (payload, r.text)

    ok = owner["client"].request("DELETE", "/api/v1/tenant", json={"confirm_slug": slug}, headers=owner_h)
    assert ok.status_code == 204 and ok.content == b""

    with _migration_conn() as conn:
        row = conn.execute("SELECT status, deleted_at FROM tenants WHERE id = %s", (tenant["id"],)).fetchone()
        assert row[0] == "closed" and row[1] is not None
        pending = conn.execute(
            "SELECT count(*) FROM refresh_tokens WHERE tenant_id = %s AND revoked_at IS NULL", (tenant["id"],),
        ).fetchone()[0]
        assert pending == 0  # sesiones del tenant revocadas
        audit = conn.execute(
            "SELECT action, changes FROM audit_log WHERE tenant_id = %s AND entity_type = 'tenant'",
            (tenant["id"],),
        ).fetchall()
        assert ("delete", {"status": {"old": "active", "new": "closed"}}) in audit

    # tras cerrar: 403 TENANT_INACTIVE con el access token vigente
    for who in (owner, admin):
        r = who["client"].get("/api/v1/tenant", headers=auth(who["token"]))
        assert r.status_code == 403 and r.json()["code"] == "TENANT_INACTIVE"
    # login: sin memberships activas -> 403 NO_ACTIVE_MEMBERSHIP
    login = client_factory().post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD},
    )
    assert login.status_code == 403 and login.json()["code"] == "NO_ACTIVE_MEMBERSHIP"
    # refresh con cookie revocada -> 401 REFRESH_INVALID y cookie borrada
    refreshed = owner["client"].post("/api/v1/auth/refresh", headers=_CSRF)
    assert refreshed.status_code == 401 and refreshed.json()["code"] == "REFRESH_INVALID"
    assert "max-age=0" in refreshed.headers["set-cookie"].lower()


def test_members_listing_filters_and_pagination(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=("admin", "member", "viewer"))
    owner = team["owner"]
    h = auth(owner["token"])

    listed = owner["client"].get("/api/v1/members", headers=h)
    assert listed.status_code == 200, listed.text
    page = listed.json()
    assert set(page) == {"items", "total", "limit", "offset"}
    assert page["total"] == 4 and page["limit"] == 25 and page["offset"] == 0
    items = page["items"]
    assert [m["role"] for m in items] == ["owner", "admin", "member", "viewer"]  # joined_at asc
    for m in items:
        assert set(m) == {"user_id", "full_name", "email", "role", "status", "joined_at"}
        assert m["status"] == "active" and m["joined_at"].endswith("Z")
    assert items[0]["email"] == "owner@example.com"
    assert all("password" not in str(m).lower() for m in items)

    # el rol member no ve emails (clave omitida por completo)
    member_view = team["member"]["client"].get("/api/v1/members", headers=auth(team["member"]["token"]))
    assert member_view.status_code == 200 and member_view.json()["total"] == 4
    for m in member_view.json()["items"]:
        assert set(m) == {"user_id", "full_name", "role", "status", "joined_at"}
    assert "example.com" not in member_view.text

    # suspender al viewer y filtrar por status
    viewer_id = team["viewer"]["user"]["id"]
    susp = owner["client"].patch(f"/api/v1/members/{viewer_id}", json={"status": "suspended"}, headers=h)
    assert susp.status_code == 200 and susp.json()["status"] == "suspended"
    assert susp.json()["email"] == "owner.viewer@example.com"  # PATCH si devuelve email al owner
    active = owner["client"].get("/api/v1/members?status=active", headers=h).json()
    assert active["total"] == 3
    suspended = owner["client"].get("/api/v1/members?status=suspended", headers=h).json()
    assert suspended["total"] == 1 and suspended["items"][0]["user_id"] == viewer_id
    removed = owner["client"].get("/api/v1/members?status=removed", headers=h).json()
    assert removed["total"] == 0 and removed["items"] == []

    # paginacion
    p1 = owner["client"].get("/api/v1/members?limit=2&offset=0", headers=h).json()
    p2 = owner["client"].get("/api/v1/members?limit=2&offset=2", headers=h).json()
    assert len(p1["items"]) == 2 and len(p2["items"]) == 2 and p1["total"] == 4
    assert {m["user_id"] for m in p1["items"]}.isdisjoint({m["user_id"] for m in p2["items"]})

    for query in ("status=deleted", "status=none", "limit=0", "limit=101", "offset=-1", "offset=10001"):
        r = owner["client"].get(f"/api/v1/members?{query}", headers=h)
        assert r.status_code == 422, (query, r.text)
        assert r.json()["code"] == "VALIDATION_ERROR"


def test_member_patch_validation_and_audit(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=("admin", "member", "viewer"))
    owner, admin, member, viewer = (team[r] for r in ("owner", "admin", "member", "viewer"))
    h = auth(owner["token"])
    member_h = auth(member["token"])

    # validaciones de body
    bad_payloads = [
        {}, {"role": None}, {"status": None}, {"role": "superadmin"}, {"status": "removed"},
        {"status": "deleted"}, {"role": "member", "extra": 1}, {"role": "viewer", "tenant_id": str(uuid.uuid4())},
    ]
    for payload in bad_payloads:
        r = owner["client"].patch(f"/api/v1/members/{viewer['user']['id']}", json=payload, headers=h)
        assert r.status_code == 422, (payload, r.text)
        assert r.json()["code"] == "VALIDATION_ERROR"
    assert owner["client"].patch("/api/v1/members/no-uuid", json={"role": "viewer"}, headers=h).status_code == 422
    missing = owner["client"].patch(f"/api/v1/members/{uuid.uuid4()}", json={"role": "viewer"}, headers=h)
    assert missing.status_code == 404 and missing.json()["code"] == "NOT_FOUND"

    # member no puede hacer PATCH (RBAC)
    denied = member["client"].patch(f"/api/v1/members/{viewer['user']['id']}", json={"role": "member"}, headers=member_h)
    assert denied.status_code == 403

    # cambio de rol + estado en una sola peticion -> una fila de auditoria con ambos cambios
    target = member["user"]["id"]
    changed = owner["client"].patch(
        f"/api/v1/members/{target}", json={"role": "admin", "status": "suspended"}, headers=h,
    )
    assert changed.status_code == 200, changed.text
    out = changed.json()
    assert out["role"] == "admin" and out["status"] == "suspended"
    assert set(out) == {"user_id", "full_name", "email", "role", "status", "joined_at"}
    audit = owner["client"].get(
        f"/api/v1/audit-log?entity_type=member&entity_id={target}", headers=h,
    ).json()
    assert audit["total"] == 1
    entry = audit["items"][0]
    assert entry["action"] == "role_change"
    assert entry["changes"] == {
        "role": {"old": "member", "new": "admin"},
        "status": {"old": "active", "new": "suspended"},
    }
    assert entry["actor_user_id"] == owner["user"]["id"] and entry["ip_address"] == "testclient"

    # PATCH sin cambios reales (mismos valores) responde 200 pero no audita
    same = owner["client"].patch(f"/api/v1/members/{target}", json={"role": "admin"}, headers=h)
    assert same.status_code == 200
    audit = owner["client"].get(
        f"/api/v1/audit-log?entity_type=member&entity_id={target}", headers=h,
    ).json()
    assert audit["total"] == 1

    # un owner no puede "auto-editarse" ni siquiera con los mismos valores -> 403
    self_same = owner["client"].patch(
        f"/api/v1/members/{owner['user']['id']}", json={"role": "owner"}, headers=h,
    )
    assert self_same.status_code == 403 and self_same.json()["code"] == "FORBIDDEN"
    # admin no puede tocar a otro admin (ahora member es admin)
    other_admin = admin["client"].patch(
        f"/api/v1/members/{target}", json={"role": "viewer"}, headers=auth(admin["token"]),
    )
    assert other_admin.status_code == 403


def test_suspend_reactivate_and_remove_member_immediate_effects(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=("member",))
    owner, member = team["owner"], team["member"]
    h = auth(owner["token"])
    uid = member["user"]["id"]
    member_h = auth(member["token"])

    # activo: todo funciona, incluido refresh
    assert member["client"].get("/api/v1/auth/me", headers=member_h).status_code == 200
    rotated = member["client"].post("/api/v1/auth/refresh", headers=_CSRF)
    assert rotated.status_code == 200, rotated.text

    # suspender: access token vigente deja de servir de inmediato (T09)
    susp = owner["client"].patch(f"/api/v1/members/{uid}", json={"status": "suspended"}, headers=h)
    assert susp.status_code == 200
    denied = member["client"].get("/api/v1/auth/me", headers=member_h)
    assert denied.status_code == 401 and denied.json()["code"] == "UNAUTHENTICATED"
    assert member["client"].get("/api/v1/projects", headers=member_h).status_code == 401
    # refresh revocado -> 401 y cookie borrada
    refresh = member["client"].post("/api/v1/auth/refresh", headers=_CSRF)
    assert refresh.status_code == 401 and refresh.json()["code"] == "REFRESH_INVALID"
    assert "max-age=0" in refresh.headers["set-cookie"].lower()
    # login: sin memberships activas
    login = client_factory().post(
        "/api/v1/auth/login", json={"email": "owner.member@example.com", "password": STRONG_PASSWORD},
    )
    assert login.status_code == 403 and login.json()["code"] == "NO_ACTIVE_MEMBERSHIP"

    # reactivar: el access token previo vuelve a servir y el login funciona
    react = owner["client"].patch(f"/api/v1/members/{uid}", json={"status": "active"}, headers=h)
    assert react.status_code == 200 and react.json()["status"] == "active"
    me = member["client"].get("/api/v1/auth/me", headers=member_h)
    assert me.status_code == 200 and me.json()["role"] == "member"
    fresh_client = client_factory()
    login_ok(fresh_client, email="owner.member@example.com")

    # eliminar (DELETE): status removed, token 401, refresh revocado, PATCH/DELETE -> 404
    deleted = owner["client"].delete(f"/api/v1/members/{uid}", headers=h)
    assert deleted.status_code == 204 and deleted.content == b""
    assert member["client"].get("/api/v1/auth/me", headers=member_h).status_code == 401
    assert owner["client"].delete(f"/api/v1/members/{uid}", headers=h).status_code == 404
    patch_removed = owner["client"].patch(f"/api/v1/members/{uid}", json={"status": "active"}, headers=h)
    assert patch_removed.status_code == 404 and patch_removed.json()["code"] == "NOT_FOUND"
    # el refresh del usuario removido quedo revocado
    refresh = fresh_client.post("/api/v1/auth/refresh", headers=_CSRF)
    assert refresh.status_code == 401 and refresh.json()["code"] == "REFRESH_INVALID"
    # sigue apareciendo en el listado con status removed
    removed = owner["client"].get("/api/v1/members?status=removed", headers=h).json()
    assert removed["total"] == 1 and removed["items"][0]["status"] == "removed"
    assert removed["items"][0]["user_id"] == uid
    # auditoria: role_change active->suspended, suspended->active, active->removed
    audit = owner["client"].get(f"/api/v1/audit-log?entity_type=member&entity_id={uid}", headers=h).json()
    changes = [e["changes"]["status"] for e in audit["items"] if "status" in e["changes"]]
    assert changes == [
        {"old": "active", "new": "removed"},
        {"old": "suspended", "new": "active"},
        {"old": "active", "new": "suspended"},
    ]


def test_member_management_from_other_tenant_is_404(client, client_factory, sent_emails):
    team_a, _ = setup_team(client, client_factory, sent_emails, roles=("member",), tenant_name="A", owner_email="a@example.com")
    other = client_factory()
    team_b_session = register_ok(other, email="b@example.com", tenant_name="B")
    a_owner = team_a["owner"]
    for method, body in (("PATCH", {"role": "viewer"}), ("DELETE", None)):
        r = a_owner["client"].request(method, f"/api/v1/members/{team_b_session['user']['id']}", json=body,
                                      headers=auth(a_owner["token"]))
        assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"
    _ = team_a["member"]
