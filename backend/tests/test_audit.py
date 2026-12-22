"""Auditoria (/api/v1/audit-log): RBAC, filtros, append-only (T20) y sin secretos (SEC-LG-01)."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from tests.conftest import (
    SETTINGS,
    STRONG_PASSWORD,
    auth,
    register_ok,
    setup_team,
    token_from_accept_url,
)


def _psycopg_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://")


def _migration_conn():
    return psycopg.connect(_psycopg_url(SETTINGS.MIGRATION_DATABASE_URL or ""), autocommit=True)


def _runtime_conn():
    return psycopg.connect(_psycopg_url(SETTINGS.DATABASE_URL), autocommit=True)


def _audit(client, token: str, query: str = ""):
    suffix = f"?{query}" if query else ""
    return client.get(f"/api/v1/audit-log{suffix}", headers=auth(token))


def _items(client, token: str, query: str = "") -> dict:
    resp = _audit(client, token, query)
    assert resp.status_code == 200, (query, resp.status_code, resp.text[:400])
    return resp.json()


def _items_params(client, token: str, **params) -> dict:
    resp = client.get("/api/v1/audit-log", headers=auth(token), params=params)
    assert resp.status_code == 200, (params, resp.status_code, resp.text[:400])
    return resp.json()


def test_audit_log_rbac_and_item_shape(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=("admin", "member", "viewer"))
    owner, admin, member, viewer = (team[r] for r in ("owner", "admin", "member", "viewer"))

    # anonimo -> 401; member y viewer -> 403 FORBIDDEN (deny-by-default)
    anon = client_factory().get("/api/v1/audit-log")
    assert anon.status_code == 401 and anon.json()["code"] == "UNAUTHENTICATED"
    for who in (member, viewer):
        denied = who["client"].get("/api/v1/audit-log", headers=auth(who["token"]))
        assert denied.status_code == 403, denied.text
        assert denied.json()["code"] == "FORBIDDEN"
        assert denied.headers["content-type"].startswith("application/problem+json")

    # owner y admin leen; el shape de cada item es exactamente el del contrato
    for who in (owner, admin):
        page = _items(who["client"], who["token"])
        assert set(page) == {"items", "total", "limit", "offset"}
        assert page["limit"] == 25 and page["offset"] == 0
        assert page["total"] == len(page["items"]) >= 1
        for item in page["items"]:
            assert set(item) == {
                "id", "actor_user_id", "entity_type", "entity_id", "action", "changes", "ip_address", "created_at",
            }
            assert isinstance(item["id"], int)
            assert isinstance(item["entity_type"], str) and isinstance(item["action"], str)
            assert uuid.UUID(item["entity_id"])
            assert item["changes"] is None or isinstance(item["changes"], dict)
            assert item["created_at"].endswith("Z")
            assert item["ip_address"] == "testclient"
            # nunca se expone tenant_id ni datos internos de la fila
            assert "tenant_id" not in item

    # el admin y el owner ven exactamente las mismas filas (mismo tenant)
    assert _items(owner["client"], owner["token"])["total"] == _items(admin["client"], admin["token"])["total"]


def test_audit_log_filters_pagination_and_validation(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=("admin",))
    owner, admin = team["owner"], team["admin"]
    owner_h, admin_h = auth(owner["token"]), auth(admin["token"])

    # acciones variadas de dos actores distintos
    p1 = owner["client"].post("/api/v1/projects", json={"name": "P1"}, headers=owner_h).json()
    p2 = admin["client"].post("/api/v1/projects", json={"name": "P2"}, headers=admin_h).json()
    patched = admin["client"].patch(f"/api/v1/projects/{p1['id']}", json={"name": "P1 bis"}, headers=admin_h)
    assert patched.status_code == 200
    t1 = owner["client"].post(f"/api/v1/projects/{p1['id']}/tasks", json={"title": "T1"}, headers=owner_h).json()
    deleted = admin["client"].delete(f"/api/v1/projects/{p2['id']}", headers=admin_h)
    assert deleted.status_code == 204

    all_items = _items(owner["client"], owner["token"], "limit=100")
    total = all_items["total"]
    # setup (register crea tenant + aceptar invitacion + login del admin = 3)
    # + 2 project create + 1 project update + 1 task create + 1 project delete = 9
    assert total == 9

    # 1) orden: created_at DESC, id DESC (estrictamente decreciente en id dentro del mismo instante)
    ids = [i["id"] for i in all_items["items"]]
    assert ids == sorted(ids, reverse=True)
    stamps = [i["created_at"] for i in all_items["items"]]
    assert stamps == sorted(stamps, reverse=True)

    # 2) filtros por entity_type / entity_id / action / actor_user_id (combinables)
    projects = _items(owner["client"], owner["token"], "entity_type=project")
    assert projects["total"] == 4
    assert {i["action"] for i in projects["items"]} == {"create", "update", "delete"}
    assert {i["entity_type"] for i in projects["items"]} == {"project"}

    p1_rows = _items(owner["client"], owner["token"], f"entity_type=project&entity_id={p1['id']}")
    assert p1_rows["total"] == 2
    assert {i["action"] for i in p1_rows["items"]} == {"create", "update"}
    assert all(i["entity_id"] == p1["id"] for i in p1_rows["items"])

    by_admin = _items(owner["client"], owner["token"], f"actor_user_id={admin['user']['id']}")
    # setup (aceptar invitacion + login) + P2 create, P1 update, P2 delete
    assert by_admin["total"] == 5
    assert all(i["actor_user_id"] == admin["user"]["id"] for i in by_admin["items"])

    by_owner = _items(owner["client"], owner["token"], f"actor_user_id={owner['user']['id']}")
    assert by_owner["total"] == 4  # register + invitar al admin + P1 create + T1 create

    creates = _items(owner["client"], owner["token"], "action=create")
    assert creates["total"] == 4  # tenant + P1 + P2 + T1
    assert {i["action"] for i in creates["items"]} == {"create"}

    only_p2_delete = _items(
        owner["client"], owner["token"],
        f"entity_type=project&action=delete&actor_user_id={admin['user']['id']}&entity_id={p2['id']}",
    )
    assert only_p2_delete["total"] == 1
    deleted_change = only_p2_delete["items"][0]["changes"]
    assert set(deleted_change) == {"deleted_at"}
    assert deleted_change["deleted_at"]["old"] is None
    assert isinstance(deleted_change["deleted_at"]["new"], str) and deleted_change["deleted_at"]["new"]

    tasks = _items(owner["client"], owner["token"], f"entity_type=task&entity_id={t1['id']}")
    assert tasks["total"] == 1 and tasks["items"][0]["action"] == "create"

    # combinacion sin coincidencias
    empty = _items(owner["client"], owner["token"], f"entity_type=task&actor_user_id={admin['user']['id']}")
    assert empty["total"] == 0 and empty["items"] == []

    # 3) filtros temporales from/to (RFC 3339 con Z u offset; naive se interpreta UTC)
    before = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    after = (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat()
    assert _items_params(owner["client"], owner["token"], **{"from": before})["total"] == total
    assert _items_params(owner["client"], owner["token"], to=after)["total"] == total
    assert _items_params(owner["client"], owner["token"], **{"from": before, "to": after})["total"] == total
    assert _items_params(owner["client"], owner["token"], to=before)["total"] == 0
    assert _items_params(owner["client"], owner["token"], **{"from": after})["total"] == 0
    # offset +02:00: el mismo instante expresado en otra zona da el mismo resultado
    plus_two = (datetime.now(timezone.utc) - timedelta(seconds=5)).astimezone(timezone(timedelta(hours=2))).isoformat()
    assert _items_params(owner["client"], owner["token"], **{"from": plus_two})["total"] == total
    # naive (sin zona) se asume UTC
    naive_utc = (datetime.now(timezone.utc) - timedelta(seconds=5)).replace(tzinfo=None).isoformat()
    assert _items_params(owner["client"], owner["token"], **{"from": naive_utc})["total"] == total

    # 4) paginacion: limit/offset sin solapes y respetando el total
    page1 = _items(owner["client"], owner["token"], "limit=4&offset=0")
    page2 = _items(owner["client"], owner["token"], "limit=4&offset=4")
    page3 = _items(owner["client"], owner["token"], "limit=4&offset=8")
    page4 = _items(owner["client"], owner["token"], "limit=4&offset=12")
    assert page1["total"] == page2["total"] == page3["total"] == total
    assert [len(p["items"]) for p in (page1, page2, page3, page4)] == [4, 4, 1, 0]
    seen = [i["id"] for p in (page1, page2, page3) for i in p["items"]]
    assert seen == ids and len(set(seen)) == total
    assert (page2["limit"], page2["offset"]) == (4, 4)

    # 5) validacion de query params -> 422 VALIDATION_ERROR (problem+json)
    for query in (
        "action=login ", "action=LOGIN", "action=approve", "entity_type=" + "x" * 51,
        "entity_id=no-uuid", "actor_user_id=123", "from=no-es-fecha", "to=31-12-2026",
        "limit=0", "limit=101", "offset=-1", "offset=10001",
    ):
        resp = _audit(owner["client"], owner["token"], query)
        assert resp.status_code == 422, (query, resp.text[:200])
        body = resp.json()
        assert body["code"] == "VALIDATION_ERROR" and body["status"] == 422
        assert resp.headers["content-type"].startswith("application/problem+json")

    # 6) aislamiento: otro tenant no ve nada de este
    other_client = client_factory()
    other = register_ok(other_client, email="otro@example.com", tenant_name="Otra")
    other_items = _items(other_client, other["access_token"], "limit=100")
    assert other_items["total"] == 1  # solo el create de su propio tenant
    assert other_items["items"][0]["entity_type"] == "tenant"
    assert other_items["items"][0]["entity_id"] == other["tenant"]["id"]
    assert other_items["items"][0]["entity_id"] != tenant["id"]
    # filtrar por entidades del tenant A desde el tenant B -> 0 filas
    foreign = _items(other_client, other["access_token"], f"entity_id={p1['id']}")
    assert foreign["total"] == 0 and foreign["items"] == []
    assert _items(other_client, other["access_token"], f"actor_user_id={owner['user']['id']}")["total"] == 0


def test_critical_operations_leave_audit_rows_without_secrets(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=("member",))
    owner, member = team["owner"], team["member"]
    owner_h, member_h = auth(owner["token"]), auth(member["token"])

    # login con password correcta -> fila action=login (entity_type=session)
    login_client = client_factory()
    login_resp = login_client.post(
        "/api/v1/auth/login", json={"email": "owner@example.com", "password": STRONG_PASSWORD},
    )
    assert login_resp.status_code == 200, login_resp.text
    raw_refresh_cookie = login_resp.cookies.get("rt")
    refreshed = login_client.post("/api/v1/auth/refresh", headers={"X-Requested-With": "XMLHttpRequest"})
    assert refreshed.status_code == 200, refreshed.text
    raw_refresh_cookie_2 = refreshed.cookies.get("rt")

    # proyecto + tarea: create / update / delete
    project = owner["client"].post("/api/v1/projects", json={"name": "Portal", "description": "d"}, headers=owner_h).json()
    project_upd = owner["client"].patch(
        f"/api/v1/projects/{project['id']}", json={"name": "Portal 2", "description": None}, headers=owner_h,
    )
    assert project_upd.status_code == 200
    task = owner["client"].post(
        f"/api/v1/projects/{project['id']}/tasks",
        json={"title": "Tarea", "priority": 3, "assignee_id": member["user"]["id"]},
        headers=owner_h,
    ).json()
    task_patch = member["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 1, "status": "in_progress"}, headers=member_h,
    )
    assert task_patch.status_code == 200, task_patch.text
    assert owner["client"].delete(f"/api/v1/tasks/{task['id']}", headers=owner_h).status_code == 204
    # proyecto nuevo para borrarlo (el primero ya tiene una tarea borrada, se puede borrar igualmente)
    assert owner["client"].delete(f"/api/v1/projects/{project['id']}", headers=owner_h).status_code == 204

    # invitacion: crear, reenviar, revocar y aceptar
    inv = owner["client"].post(
        "/api/v1/invitations", json={"email": "nuevo@example.com", "role": "viewer"}, headers=owner_h,
    )
    assert inv.status_code == 201, inv.text
    inv_body = inv.json()
    raw_invite_token = token_from_accept_url(sent_emails.sent[-1]["accept_url"])
    resent = owner["client"].post(f"/api/v1/invitations/{inv_body['id']}/resend", headers=owner_h)
    assert resent.status_code == 200, resent.text
    raw_invite_token_resent = token_from_accept_url(sent_emails.sent[-1]["accept_url"])
    revoked = owner["client"].delete(f"/api/v1/invitations/{inv_body['id']}", headers=owner_h)
    assert revoked.status_code == 204

    inv2 = owner["client"].post(
        "/api/v1/invitations", json={"email": "tercero@example.com", "role": "viewer"}, headers=owner_h,
    )
    assert inv2.status_code == 201
    raw_invite_token_2 = token_from_accept_url(sent_emails.sent[-1]["accept_url"])
    accept_client = client_factory()
    accepted = accept_client.post(
        "/api/v1/invitations/accept",
        json={"token": raw_invite_token_2, "password": STRONG_PASSWORD, "full_name": "Tercero"},
    )
    assert accepted.status_code == 200, accepted.text

    # cambio de rol/estado de miembro y update de tenant
    member_update = owner["client"].patch(
        f"/api/v1/members/{member['user']['id']}", json={"role": "viewer"}, headers=owner_h,
    )
    assert member_update.status_code == 200, member_update.text
    tenant_update = owner["client"].patch("/api/v1/tenant", json={"name": "Acme Renombrada"}, headers=owner_h)
    assert tenant_update.status_code == 200

    listing = _items(owner["client"], owner["token"], "limit=100")
    items = listing["items"]

    def find(**criteria):
        return [
            i for i in items
            if all(i.get(k) == v for k, v in criteria.items())
        ]

    # cada operacion critica deja su fila con la accion del catalogo
    assert find(entity_type="tenant", action="update", entity_id=tenant["id"])
    assert find(entity_type="tenant", action="create", entity_id=tenant["id"])
    assert find(entity_type="project", action="create", entity_id=project["id"])
    assert find(entity_type="project", action="update", entity_id=project["id"])
    assert find(entity_type="project", action="delete", entity_id=project["id"])
    assert find(entity_type="task", action="create", entity_id=task["id"])
    assert find(entity_type="task", action="update", entity_id=task["id"])
    assert find(entity_type="task", action="delete", entity_id=task["id"])
    assert len(find(entity_type="invitation", action="invite", entity_id=inv_body["id"])) == 3  # create + resend + revoke
    assert len(find(entity_type="invitation", action="invite", entity_id=inv2.json()["id"])) == 2  # create + accept
    assert find(entity_type="member", action="role_change", entity_id=member["user"]["id"])
    assert find(entity_type="session", action="login", entity_id=owner["user"]["id"])
    assert {i["action"] for i in items} <= {"create", "update", "delete", "login", "role_change", "invite"}

    # el detalle de cambios es {campo: {old, new}} y contiene los valores esperados
    proj_upd = find(entity_type="project", action="update", entity_id=project["id"])[0]
    assert proj_upd["changes"] == {"name": {"old": "Portal", "new": "Portal 2"}, "description": {"old": "d", "new": None}}
    task_upd = find(entity_type="task", action="update", entity_id=task["id"])[0]
    assert task_upd["changes"]["status"] == {"old": "todo", "new": "in_progress"}
    assert task_upd["actor_user_id"] == member["user"]["id"]
    role_change = find(entity_type="member", action="role_change", entity_id=member["user"]["id"])[0]
    assert role_change["changes"] == {"role": {"old": "member", "new": "viewer"}}
    inv_changes = [i["changes"] for i in find(entity_type="invitation", action="invite", entity_id=inv_body["id"])]
    assert {"role": {"old": None, "new": "viewer"}} in inv_changes  # crear
    assert {"revoked": {"old": False, "new": True}} in inv_changes  # revocar
    resend_changes = [c for c in inv_changes if set(c) == {"expires_at"}]
    assert len(resend_changes) == 1 and resend_changes[0]["expires_at"]["new"] > resend_changes[0]["expires_at"]["old"]
    accepted_inv = find(entity_type="invitation", action="invite", entity_id=inv2.json()["id"])
    accepted_changes = [i["changes"] for i in accepted_inv]
    assert {"accepted_by": {"old": None, "new": accepted.json()["user"]["id"]}} in accepted_changes
    assert {"role": {"old": None, "new": "viewer"}} in accepted_changes
    assert find(entity_type="session", action="login", entity_id=owner["user"]["id"])[0]["changes"] is None

    # SEC-LG-01: ni passwords, ni tokens, ni hashes en changes / respuesta
    raw = json.dumps(listing, ensure_ascii=False)
    lowered = raw.lower()
    for forbidden in (
        STRONG_PASSWORD.lower(), STRONG_PASSWORD, "$argon2", "argon2id", "password", "token_hash",
        "password_hash", "access_token", "refresh_token", "eyj", "bearer", "nuevo@example.com",
        "tercero@example.com", raw_invite_token, raw_invite_token_resent, raw_invite_token_2,
        raw_refresh_cookie or "<none>", raw_refresh_cookie_2 or "<none>",
        "correct-horse", "dummy-password",
    ):
        assert forbidden.lower() not in lowered, f"secreto filtrado en audit-log: {forbidden[:12]}..."
    # en BD tampoco hay tokens en changes jsonb
    with _migration_conn() as conn:
        rows = conn.execute("SELECT changes::text FROM audit_log WHERE changes IS NOT NULL").fetchall()
        db_text = " ".join(r[0] for r in rows).lower()
        for forbidden in ("$argon2", "token_hash", "eyj", raw_invite_token.lower(), raw_invite_token_2.lower()):
            assert forbidden.lower() not in db_text

    # las passwords de los usuarios siguen siendo hash Argon2id (no se guardaron en claro)
    with _migration_conn() as conn:
        hashes = [r[0] for r in conn.execute("SELECT password_hash FROM users").fetchall()]
        assert hashes and all(h.startswith("$argon2id$") for h in hashes)


def test_audit_log_is_append_only_for_app_runtime_t20(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])
    assert owner["client"].post("/api/v1/projects", json={"name": "P"}, headers=h).status_code == 201

    with _migration_conn() as conn:
        before = conn.execute("SELECT id, tenant_id, action, changes FROM audit_log ORDER BY id").fetchall()
        assert len(before) >= 2  # register (tenant create) + project create
        target_id = before[0][0]

    # T20: app_runtime no tiene UPDATE ni DELETE sobre audit_log
    with _runtime_conn() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE audit_log SET action = 'delete' WHERE id = %s", (target_id,))
    with _runtime_conn() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM audit_log WHERE id = %s", (target_id,))
    with _runtime_conn() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("TRUNCATE audit_log")

    # privilegios efectivos en el catalogo: solo SELECT e INSERT para app_runtime
    with _migration_conn() as conn:
        privs = {
            r[0]
            for r in conn.execute(
                "SELECT privilege_type FROM information_schema.role_table_grants "
                "WHERE grantee = 'app_runtime' AND table_schema = 'public' AND table_name = 'audit_log'"
            ).fetchall()
        }
        assert privs == {"SELECT", "INSERT"}
        grants = conn.execute(
            "SELECT has_table_privilege('app_runtime', 'public.audit_log', 'UPDATE'), "
            "has_table_privilege('app_runtime', 'public.audit_log', 'DELETE'), "
            "has_table_privilege('app_runtime', 'public.audit_log', 'TRUNCATE')"
        ).fetchone()
        assert tuple(grants) == (False, False, False)

    # las filas siguen intactas
    with _migration_conn() as conn:
        after = conn.execute("SELECT id, tenant_id, action, changes FROM audit_log ORDER BY id").fetchall()
        assert after == before

    # app_runtime sin set_config no ve filas (FORCE RLS), pero puede insertar dentro de su tenant
    with _runtime_conn() as conn:
        assert conn.execute("SELECT count(*) FROM audit_log").fetchone()[0] == 0

    # incluso el dueno de las tablas (migrador) no tiene un trigger que lo impida, pero los
    # permisos del rol de runtime si: se comprueba que audit_log no otorga nada a PUBLIC
    with _migration_conn() as conn:
        pub = conn.execute(
            "SELECT has_table_privilege('public', 'public.audit_log', 'UPDATE'), "
            "has_table_privilege('public', 'public.audit_log', 'DELETE')"
        ).fetchone()
        assert tuple(pub) == (False, False)
        # el tenant_id de cada fila es el del tenant que la genero
        assert {r[1] for r in before} == {uuid.UUID(tenant["id"])}
