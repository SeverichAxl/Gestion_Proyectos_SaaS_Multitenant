"""T04 matriz RBAC, T05 ABAC member, T06 gestion de roles, T07 ultimo owner."""
from __future__ import annotations

import threading

import pytest

from tests.conftest import auth, setup_team

ROLES = ("owner", "admin", "member", "viewer")
DENY = {"status": 403, "code": "FORBIDDEN"}

# (id, roles_permitidos). El resto debe recibir 403 FORBIDDEN.
ALLOWED: dict[str, set[str]] = {
    "tenant:get": {"owner", "admin", "member", "viewer"},
    "tenant:patch": {"owner", "admin"},
    "members:get": {"owner", "admin", "member", "viewer"},
    "members:patch": {"owner", "admin"},
    "projects:get": {"owner", "admin", "member", "viewer"},
    "projects:post": {"owner", "admin", "member"},
    "projects:get_one": {"owner", "admin", "member", "viewer"},
    "projects:patch_own": {"owner", "admin", "member"},  # member es creador del proyecto
    "projects:patch_foreign": {"owner", "admin"},  # member recibe 403 por ABAC (T05)
    "projects:delete": {"owner", "admin"},
    "tasks:list": {"owner", "admin", "member", "viewer"},
    "tasks:post": {"owner", "admin", "member"},
    "tasks:get": {"owner", "admin", "member", "viewer"},
    "tasks:patch_foreign": {"owner", "admin"},  # member no es creador ni asignado (T05)
    "tasks:patch_assigned": {"owner", "admin", "member"},
    "tasks:patch_created": {"owner", "admin", "member"},
    "tasks:delete_foreign": {"owner", "admin"},
    "tasks:delete_created": {"owner", "admin", "member"},
    "tasks:mine": {"owner", "admin", "member", "viewer"},
    "audit:get": {"owner", "admin"},
    "invitations:post": {"owner", "admin"},
    "invitations:get": {"owner", "admin"},
    "invitations:resend": {"owner", "admin"},
    "invitations:delete": {"owner", "admin"},
    "auth:me": {"owner", "admin", "member", "viewer"},
    # viewer se elimina a si mismo ("salir del tenant", SEC-AZ-13): permitido salvo ultimo owner
    "members:delete": {"owner", "admin", "viewer"},
}


@pytest.mark.parametrize("role", ROLES)
def test_rbac_matrix_t04(role, client, client_factory, sent_emails):
    team, _tenant = setup_team(client, client_factory, sent_emails)
    actor = team[role]
    h = auth(actor["token"])
    c = actor["client"]
    owner, member = team["owner"], team["member"]
    viewer_id = team["viewer"]["user"]["id"]
    member_id = member["user"]["id"]

    # Recursos de apoyo (creados con clientes con permiso, independientemente del rol probado)
    p_owner = owner["client"].post("/api/v1/projects", json={"name": "Proyecto Owner"}, headers=auth(owner["token"])).json()["id"]
    p_member = member["client"].post("/api/v1/projects", json={"name": "Proyecto Member"}, headers=auth(member["token"])).json()["id"]
    t_owner = owner["client"].post(
        f"/api/v1/projects/{p_owner}/tasks", json={"title": "Tarea owner"}, headers=auth(owner["token"]),
    ).json()["id"]
    t_assigned = owner["client"].post(
        f"/api/v1/projects/{p_owner}/tasks",
        json={"title": "Asignada a member", "assignee_id": member_id}, headers=auth(owner["token"]),
    ).json()["id"]
    t_member = member["client"].post(
        f"/api/v1/projects/{p_member}/tasks", json={"title": "Tarea de member"}, headers=auth(member["token"]),
    ).json()["id"]
    t_member_delete = member["client"].post(
        f"/api/v1/projects/{p_member}/tasks", json={"title": "Borrable por member"}, headers=auth(member["token"]),
    ).json()["id"]
    pending = owner["client"].post(
        "/api/v1/invitations", json={"email": "pendiente@example.com", "role": "viewer"},
        headers=auth(owner["token"]),
    )
    assert pending.status_code == 201, pending.text
    pending_id = pending.json()["id"]
    p_delete = owner["client"].post(
        "/api/v1/projects", json={"name": f"Borrable {role}"}, headers=auth(owner["token"]),
    ).json()["id"]

    def check(key: str, resp, ok_statuses: tuple[int, ...]):
        if role in ALLOWED[key]:
            assert resp.status_code in ok_statuses, (key, role, resp.status_code, resp.text)
        else:
            assert resp.status_code == 403, (key, role, resp.status_code, resp.text)
            body = resp.json()
            assert body["code"] == "FORBIDDEN", (key, body)
            assert resp.headers["content-type"].startswith("application/problem+json"), key

    # --- tenant ---
    check("tenant:get", c.get("/api/v1/tenant", headers=h), (200,))
    check("tenant:patch", c.patch("/api/v1/tenant", json={"name": "Acme Renombrado"}, headers=h), (200,))

    # --- members ---
    members = c.get("/api/v1/members", headers=h)
    check("members:get", members, (200,))
    if role in ("owner", "admin"):
        assert all("email" in m for m in members.json()["items"])
    else:
        # member:read_email no esta en el rol: la clave email se omite por completo
        assert all("email" not in m for m in members.json()["items"])
        assert "email" not in members.text
    check("members:patch", c.patch(f"/api/v1/members/{viewer_id}", json={"role": "viewer"}, headers=h), (200,))

    # --- projects ---
    check("projects:get", c.get("/api/v1/projects", headers=h), (200,))
    resp = c.post("/api/v1/projects", json={"name": f"Proyecto {role}"}, headers=h)
    check("projects:post", resp, (201,))
    check("projects:get_one", c.get(f"/api/v1/projects/{p_owner}", headers=h), (200,))
    check("projects:patch_own", c.patch(f"/api/v1/projects/{p_member}", json={"description": f"por {role}"}, headers=h), (200,))
    check("projects:patch_foreign", c.patch(f"/api/v1/projects/{p_owner}", json={"description": "x"}, headers=h), (200,))
    check("projects:delete", c.delete(f"/api/v1/projects/{p_delete}", headers=h), (204,))

    # --- tasks ---
    check("tasks:list", c.get(f"/api/v1/projects/{p_owner}/tasks", headers=h), (200,))
    check("tasks:post", c.post(f"/api/v1/projects/{p_owner}/tasks", json={"title": f"Tarea {role}"}, headers=h), (201,))
    check("tasks:get", c.get(f"/api/v1/tasks/{t_owner}", headers=h), (200,))
    check(
        "tasks:patch_foreign",
        c.patch(f"/api/v1/tasks/{t_owner}", json={"version": 1, "status": "in_progress"}, headers=h),
        (200,),
    )
    check(
        "tasks:patch_assigned",
        c.patch(f"/api/v1/tasks/{t_assigned}", json={"version": 1, "status": "in_progress"}, headers=h),
        (200,),
    )
    check(
        "tasks:patch_created",
        c.patch(f"/api/v1/tasks/{t_member}", json={"version": 1, "status": "in_progress"}, headers=h),
        (200,),
    )
    check("tasks:delete_foreign", c.delete(f"/api/v1/tasks/{t_owner}", headers=h), (204,))
    check("tasks:delete_created", c.delete(f"/api/v1/tasks/{t_member_delete}", headers=h), (204,))
    check("tasks:mine", c.get("/api/v1/tasks?assignee=me", headers=h), (200,))

    # --- audit ---
    check("audit:get", c.get("/api/v1/audit-log", headers=h), (200,))

    # --- invitations ---
    created = c.post("/api/v1/invitations", json={"email": f"nuevo-{role}@example.com", "role": "viewer"}, headers=h)
    check("invitations:post", created, (201,))
    if created.status_code == 201:
        assert "token" not in created.text and "token_hash" not in created.text
    check("invitations:get", c.get("/api/v1/invitations", headers=h), (200,))
    check("invitations:resend", c.post(f"/api/v1/invitations/{pending_id}/resend", headers=h), (200,))
    check("invitations:delete", c.delete(f"/api/v1/invitations/{pending_id}", headers=h), (204,))

    # --- auth/me ---
    me = c.get("/api/v1/auth/me", headers=h)
    check("auth:me", me, (200,))
    if me.status_code == 200:
        perms = set(me.json()["permissions"])
        assert ("audit:read" in perms) == (role in ("owner", "admin"))
        assert ("project:create" in perms) == (role in ("owner", "admin", "member"))

    # --- members:delete al final (elimina al viewer) ---
    check("members:delete", c.delete(f"/api/v1/members/{viewer_id}", headers=h), (204,))


def test_abac_member_tasks_assigned_but_not_creator(client, client_factory, sent_emails):
    """T05: member asignado puede actualizar pero no borrar una tarea ajena."""
    team, _ = setup_team(client, client_factory, sent_emails, roles=("member",))
    owner, member = team["owner"], team["member"]
    project_id = owner["client"].post(
        "/api/v1/projects", json={"name": "P"}, headers=auth(owner["token"]),
    ).json()["id"]
    task_id = owner["client"].post(
        f"/api/v1/projects/{project_id}/tasks",
        json={"title": "Asignada", "assignee_id": member["user"]["id"]},
        headers=auth(owner["token"]),
    ).json()["id"]

    ok = member["client"].patch(
        f"/api/v1/tasks/{task_id}", json={"version": 1, "status": "in_progress"},
        headers=auth(member["token"]),
    )
    assert ok.status_code == 200 and ok.json()["version"] == 2
    denied = member["client"].delete(f"/api/v1/tasks/{task_id}", headers=auth(member["token"]))
    assert denied.status_code == 403 and denied.json()["code"] == "FORBIDDEN"
    # el owner si puede borrarla
    assert owner["client"].delete(f"/api/v1/tasks/{task_id}", headers=auth(owner["token"])).status_code == 204


def test_admin_role_rules_t06(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=("admin", "member", "viewer"))
    owner, admin, member, _viewer = team["owner"], team["admin"], team["member"], team["viewer"]
    owner_id, admin_id, member_id, viewer_id = (team[r]["user"]["id"] for r in ("owner", "admin", "member", "viewer"))

    # admin no puede promover a owner ni a admin
    for target, payload in (
        (member_id, {"role": "admin"}),
        (viewer_id, {"role": "admin"}),
        (admin_id, {"role": "owner"}),
        (viewer_id, {"role": "owner"}),
    ):
        r = admin["client"].patch(f"/api/v1/members/{target}", json=payload, headers=auth(admin["token"]))
        assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN", (target, payload, r.text)

    # admin no puede editar ni eliminar a un owner, ni cambiar el rol de un admin
    r = admin["client"].patch(f"/api/v1/members/{owner_id}", json={"status": "suspended"}, headers=auth(admin["token"]))
    assert r.status_code == 403
    r = admin["client"].patch(f"/api/v1/members/{admin_id}", json={"role": "member"}, headers=auth(admin["token"]))
    assert r.status_code == 403
    r = admin["client"].delete(f"/api/v1/members/{owner_id}", headers=auth(admin["token"]))
    assert r.status_code == 403

    # admin si puede gestionar member <-> viewer
    ok = admin["client"].patch(f"/api/v1/members/{member_id}", json={"role": "viewer"}, headers=auth(admin["token"]))
    assert ok.status_code == 200 and ok.json()["role"] == "viewer"
    ok = admin["client"].patch(f"/api/v1/members/{member_id}", json={"role": "member"}, headers=auth(admin["token"]))
    assert ok.status_code == 200 and ok.json()["role"] == "member"
    susp = admin["client"].patch(f"/api/v1/members/{viewer_id}", json={"status": "suspended"}, headers=auth(admin["token"]))
    assert susp.status_code == 200 and susp.json()["status"] == "suspended"

    # admin no puede invitar con rol admin (pero si member/viewer)
    r = admin["client"].post("/api/v1/invitations", json={"email": "a@example.com", "role": "admin"},
                             headers=auth(admin["token"]))
    assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN"
    for i, role in enumerate(("member", "viewer")):
        r = admin["client"].post("/api/v1/invitations", json={"email": f"ok{i}@example.com", "role": role},
                                 headers=auth(admin["token"]))
        assert r.status_code == 201, r.text

    # auto-cambio de rol/estado: nadie puede (admin, member, owner con otro owner)
    for who in (admin, member):
        r = who["client"].patch(
            f"/api/v1/members/{who['user']['id']}", json={"role": "viewer"}, headers=auth(who["token"]),
        )
        assert r.status_code == 403, (who["user"]["email"], r.text)
    r = member["client"].patch(f"/api/v1/members/{member_id}", json={"status": "suspended"}, headers=auth(member["token"]))
    assert r.status_code == 403

    # owner promueve a admin a owner -> ahora hay 2 owners
    promoted = owner["client"].patch(f"/api/v1/members/{admin_id}", json={"role": "owner"}, headers=auth(owner["token"]))
    assert promoted.status_code == 200 and promoted.json()["role"] == "owner"
    # con 2 owners, el owner original ya no es "ultimo owner": auto-cambio -> 403 (SEC-AZ-13)
    self_change = owner["client"].patch(
        f"/api/v1/members/{owner_id}", json={"role": "admin"}, headers=auth(owner["token"]),
    )
    assert self_change.status_code == 403 and self_change.json()["code"] == "FORBIDDEN"
    # pero el otro owner si puede degradarlo (quedan owners activos)
    demoted = admin["client"].patch(
        f"/api/v1/members/{owner_id}", json={"role": "admin"}, headers=auth(admin["token"]),
    )
    assert demoted.status_code == 200 and demoted.json()["role"] == "admin"


def test_non_owner_can_self_leave_and_loses_session(client, client_factory, sent_emails):
    """SEC-AZ-13: salir del tenant por uno mismo se permite (salvo ultimo owner)."""
    team, _ = setup_team(client, client_factory, sent_emails, roles=("admin",))
    admin = team["admin"]
    left = admin["client"].delete(f"/api/v1/members/{admin['user']['id']}", headers=auth(admin["token"]))
    assert left.status_code == 204, left.text
    assert admin["client"].get("/api/v1/auth/me", headers=auth(admin["token"])).status_code == 401
    members = team["owner"]["client"].get("/api/v1/members", headers=auth(team["owner"]["token"])).json()
    row = next(m for m in members["items"] if m["user_id"] == admin["user"]["id"])
    assert row["status"] == "removed"
    # y no puede volver a entrar por login
    again = client_factory().post(
        "/api/v1/auth/login", json={"email": "owner.admin@example.com", "password": "Correct-Horse-Battery-9!"},
    )
    assert again.status_code == 403 and again.json()["code"] == "NO_ACTIVE_MEMBERSHIP"


def test_last_owner_t07(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=("admin",))
    owner, admin = team["owner"], team["admin"]
    owner_id = owner["user"]["id"]
    h = auth(owner["token"])

    # unico owner no puede degradarse ni suspenderse -> 409 LAST_OWNER
    for payload in ({"role": "admin"}, {"role": "member"}, {"status": "suspended"}):
        r = owner["client"].patch(f"/api/v1/members/{owner_id}", json=payload, headers=h)
        assert r.status_code == 409, (payload, r.text)
        assert r.json()["code"] == "LAST_OWNER"

    # ni salir del tenant -> 409 LAST_OWNER
    leave = owner["client"].delete(f"/api/v1/members/{owner_id}", headers=h)
    assert leave.status_code == 409 and leave.json()["code"] == "LAST_OWNER"
    # sigue siendo owner activo
    me = owner["client"].get("/api/v1/auth/me", headers=h)
    assert me.status_code == 200 and me.json()["role"] == "owner"

    # al promover a un segundo owner, ya puede salir (queda 1 owner activo)
    admin_id = admin["user"]["id"]
    promoted = owner["client"].patch(f"/api/v1/members/{admin_id}", json={"role": "owner"}, headers=h)
    assert promoted.status_code == 200, promoted.text
    # ... pero antes de salir, el otro owner NO puede suspenderlo si quedaria solo? hay 2 owners -> si puede
    left = owner["client"].delete(f"/api/v1/members/{owner_id}", headers=h)
    assert left.status_code == 204, left.text
    assert owner["client"].get("/api/v1/auth/me", headers=h).status_code == 401

    # ahora el admin (unico owner activo) tampoco puede degradarse -> 409
    r = admin["client"].patch(f"/api/v1/members/{admin_id}", json={"role": "admin"}, headers=auth(admin["token"]))
    assert r.status_code == 409 and r.json()["code"] == "LAST_OWNER"


def test_last_owner_concurrent_demotions_no_race(client, client_factory, sent_emails):
    """T07: dos owners se degradan a la vez; exactamente uno gana y nunca quedan 0 owners.

    Resultados validos (ambos libres de carrera):
      - [200, 409]: las dos peticiones se solapan; la segunda espera el FOR UPDATE y,
        al quedar un solo owner activo, recibe 409 LAST_OWNER.
      - [200, 403]: una peticion termina antes de que la otra se autentique; quien pierde
        ya es admin y no puede gestionar a un owner (SEC-AZ-12 -> 403 FORBIDDEN).
    """
    team, _ = setup_team(client, client_factory, sent_emails, roles=("admin",))
    first, second = client_factory(), client_factory()
    second_admin = invite_and_accept_second_owner(client, team, sent_emails, second)
    owner_a = team["owner"]
    owner_b = second_admin

    target_a = owner_a["user"]["id"]
    target_b = owner_b["user"]["id"]
    barrier = threading.Barrier(2)
    results: dict[str, int] = {}

    def demote(name: str, cl, token: str, target: str) -> None:
        barrier.wait()
        resp = cl.patch(f"/api/v1/members/{target}", json={"role": "admin"}, headers=auth(token))
        results[name] = resp.status_code

    t1 = threading.Thread(target=demote, args=("a_demotes_b", owner_a["client"], owner_a["token"], target_b))
    t2 = threading.Thread(target=demote, args=("b_demotes_a", second, owner_b["token"], target_a))
    t1.start()
    t2.start()
    t1.join(timeout=20)
    t2.join(timeout=20)

    assert sorted(results.values()) in ([200, 409], [200, 403]), results
    # debe quedar exactamente 1 owner activo
    listing = owner_a["client"].get("/api/v1/members?status=active", headers=auth(owner_a["token"]))
    if listing.status_code == 200:
        active_owners = [m for m in listing.json()["items"] if m["role"] == "owner"]
        assert len(active_owners) == 1
    _ = first


def invite_and_accept_second_owner(client, team, sent_emails, second_client) -> dict:
    """Invita a un segundo usuario como admin y el owner lo promueve a owner."""
    from tests.conftest import invite_and_accept

    owner = team["owner"]
    session = invite_and_accept(
        client, owner["token"], second_client, sent_emails,
        email="segundo.owner@example.com", role="admin", full_name="Segundo Owner",
    )
    promoted = client.patch(
        f"/api/v1/members/{session['user']['id']}", json={"role": "owner"}, headers=auth(owner["token"]),
    )
    assert promoted.status_code == 200, promoted.text
    return {"client": second_client, "token": session["access_token"], "user": session["user"]}
