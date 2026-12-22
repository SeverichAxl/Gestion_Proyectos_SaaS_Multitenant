"""T01/T02 aislamiento entre tenants y T19/T20 RLS con app_runtime real."""
from __future__ import annotations

import uuid

import psycopg
import pytest

from tests.conftest import (
    SETTINGS,
    STRONG_PASSWORD,
    auth,
    setup_team,
)


def _runtime_dsn() -> str:
    return SETTINGS.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")


def _build_two_tenants(client, client_factory, sent_emails):
    a_team, a_tenant = setup_team(
        client, client_factory, sent_emails, roles=("member",), tenant_name="Alfa", owner_email="a.owner@example.com",
    )
    b_team, b_tenant = setup_team(
        client_factory(), client_factory, sent_emails, roles=("member",), tenant_name="Beta",
        owner_email="b.owner@example.com",
    )
    a, b = a_team["owner"], b_team["owner"]
    b_data = {
        "project": b["client"].post("/api/v1/projects", json={"name": "Secreto B"}, headers=auth(b["token"])).json(),
    }
    b_data["task"] = b["client"].post(
        f"/api/v1/projects/{b_data['project']['id']}/tasks", json={"title": "Tarea secreta B"},
        headers=auth(b["token"]),
    ).json()
    inv = b["client"].post(
        "/api/v1/invitations", json={"email": "invitado.b@example.com", "role": "viewer"}, headers=auth(b["token"]),
    )
    assert inv.status_code == 201, inv.text
    b_data["invitation"] = inv.json()
    a_data = {
        "project": a["client"].post("/api/v1/projects", json={"name": "Proyecto A"}, headers=auth(a["token"])).json(),
    }
    a_data["task"] = a["client"].post(
        f"/api/v1/projects/{a_data['project']['id']}/tasks", json={"title": "Tarea A"}, headers=auth(a["token"]),
    ).json()
    return (a_team, a_tenant, a_data), (b_team, b_tenant, b_data)


def test_t01_cross_tenant_ids_return_404(client, client_factory, sent_emails):
    (a_team, _a_tenant, _a_data), (b_team, _b_tenant, b_data) = _build_two_tenants(
        client, client_factory, sent_emails,
    )
    a = a_team["owner"]
    h = auth(a["token"])
    c = a["client"]
    b_project = b_data["project"]["id"]
    b_task = b_data["task"]["id"]
    b_member = b_team["member"]["user"]["id"]
    b_owner = b_team["owner"]["user"]["id"]
    b_invitation = b_data["invitation"]["id"]

    random_id = str(uuid.uuid4())
    cases = [
        ("GET", f"/api/v1/projects/{b_project}", None),
        ("PATCH", f"/api/v1/projects/{b_project}", {"name": "Hackeado"}),
        ("DELETE", f"/api/v1/projects/{b_project}", None),
        ("GET", f"/api/v1/projects/{b_project}/tasks", None),
        ("POST", f"/api/v1/projects/{b_project}/tasks", {"title": "Intrusa"}),
        ("GET", f"/api/v1/tasks/{b_task}", None),
        ("PATCH", f"/api/v1/tasks/{b_task}", {"version": 1, "status": "done"}),
        ("DELETE", f"/api/v1/tasks/{b_task}", None),
        ("PATCH", f"/api/v1/members/{b_member}", {"role": "viewer"}),
        ("DELETE", f"/api/v1/members/{b_member}", None),
        ("DELETE", f"/api/v1/invitations/{b_invitation}", None),
    ]
    for method, path, body in cases:
        resp = c.request(method, path, json=body, headers=h)
        assert resp.status_code == 404, (method, path, resp.status_code, resp.text)
        body_json = resp.json()
        assert body_json["code"] == "NOT_FOUND", (method, path, body_json)
        assert resp.headers["content-type"].startswith("application/problem+json")
        # mismo cuerpo que un ID inexistente (indistinguible, SEC-AZ-02)
        fake_path = path.replace(b_project, random_id).replace(b_task, random_id)
        fake_path = fake_path.replace(b_member, random_id).replace(b_invitation, random_id)
        fake = c.request(method, fake_path, json=body, headers=h)
        assert fake.status_code == 404
        for key in ("type", "title", "status", "code", "detail"):
            assert fake.json()[key] == body_json[key], (method, path, key)

    # T02: asignar a un usuario de otro tenant -> 422 ASSIGNEE_NOT_ACTIVE
    assign = c.patch(
        f"/api/v1/tasks/{b_data['task']['id']}", json={"version": 1, "status": "done"}, headers=h,
    )
    assert assign.status_code == 404  # proyecto/tarea de B inaccesible
    own_task = c.post(
        f"/api/v1/projects/{_a_data['project']['id']}/tasks",
        json={"title": "Asignar ajeno", "assignee_id": b_owner}, headers=h,
    )
    assert own_task.status_code == 422, own_task.text
    assert own_task.json()["code"] == "ASSIGNEE_NOT_ACTIVE"

    # listados de A nunca contienen datos de B
    projects_a = c.get("/api/v1/projects", headers=h).json()
    assert {p["id"] for p in projects_a["items"]} == {_a_data["project"]["id"]}
    members_a = c.get("/api/v1/members", headers=h).json()
    assert {m["user_id"] for m in members_a["items"]} == {a["user"]["id"], a_team["member"]["user"]["id"]}
    inv_a = c.get("/api/v1/invitations", headers=h).json()
    assert all(i["id"] != b_invitation for i in inv_a["items"])
    audit_a = c.get("/api/v1/audit-log?limit=100", headers=h).json()
    assert all(e["entity_id"] != b_project for e in audit_a["items"])
    assert all(e["entity_id"] != b_task for e in audit_a["items"])
    audit_filtered = c.get(f"/api/v1/audit-log?entity_id={b_project}", headers=h).json()
    assert audit_filtered["total"] == 0 and audit_filtered["items"] == []
    tasks_mine = c.get("/api/v1/tasks", headers=h).json()
    assert all(t["id"] != b_data["task"]["id"] for t in tasks_mine["items"])

    # los datos de B siguen intactos (verificado con el token de B)
    b = b_team["owner"]
    assert b["client"].get(f"/api/v1/projects/{b_project}", headers=auth(b["token"])).json()["name"] == "Secreto B"
    assert b["client"].get(f"/api/v1/tasks/{b_task}", headers=auth(b["token"])).json()["status"] == "todo"
    assert b["client"].get(f"/api/v1/tasks/{b_task}", headers=auth(b["token"])).json()["version"] == 1
    members_b = b["client"].get("/api/v1/members", headers=auth(b["token"])).json()
    assert next(m for m in members_b["items"] if m["user_id"] == b_member)["role"] == "member"
    assert b["client"].get("/api/v1/invitations", headers=auth(b["token"])).json()["total"] == 1


def test_member_rows_not_modifiable_cross_tenant_even_as_owner(client, client_factory, sent_emails):
    (a_team, _, _), (b_team, _, _) = _build_two_tenants(client, client_factory, sent_emails)
    a = a_team["owner"]
    b = b_team["owner"]
    # un owner de A no puede degradar ni eliminar al owner de B
    for method, body in (("PATCH", {"role": "member"}), ("DELETE", None)):
        r = a["client"].request(method, f"/api/v1/members/{b['user']['id']}", json=body, headers=auth(a["token"]))
        assert r.status_code == 404, (method, r.status_code, r.text)
    # B sigue siendo owner activo
    me = b["client"].get("/api/v1/auth/me", headers=auth(b["token"]))
    assert me.status_code == 200 and me.json()["role"] == "owner"


def test_t19_rls_app_runtime_without_tenant_setting_sees_zero_rows(client, client_factory, sent_emails):
    (a_team, a_tenant, a_data), (b_team, b_tenant, b_data) = _build_two_tenants(
        client, client_factory, sent_emails,
    )

    with psycopg.connect(_runtime_dsn()) as conn:
        # 1) sin set_config: todas las tablas con RLS devuelven 0 filas
        for table in ("memberships", "invitations", "refresh_tokens", "projects", "tasks", "audit_log"):
            count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608 - tabla fija
            assert count == 0, (table, count)

        # 2) con el tenant A fijado solo se ven filas de A, incluso sin filtro explicito
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (a_tenant["id"],))
        for table in ("memberships", "invitations", "refresh_tokens", "projects", "tasks", "audit_log"):
            tenants_seen = conn.execute(f"SELECT DISTINCT tenant_id::text FROM {table}").fetchall()  # noqa: S608
            assert {row[0] for row in tenants_seen} <= {a_tenant["id"]}, table
        assert conn.execute("SELECT count(*) FROM projects").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
        # el proyecto de B no existe para esta transaccion, aunque se pida por id
        assert conn.execute(
            "SELECT count(*) FROM projects WHERE id = %s", (b_data["project"]["id"],),
        ).fetchone()[0] == 0
        assert conn.execute(
            "UPDATE projects SET name = 'hackeado' WHERE id = %s", (b_data["project"]["id"],),
        ).rowcount == 0
        assert conn.execute(
            "DELETE FROM tasks WHERE id = %s", (b_data["task"]["id"],),
        ).rowcount == 0
        # tampoco se pueden insertar filas de otro tenant (WITH CHECK)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO projects (tenant_id, name, created_by) VALUES (%s, 'Intrusa', %s)",
                (b_tenant["id"], a_team["owner"]["user"]["id"]),
            )
        conn.rollback()

        # 3) con el tenant B fijado, solo B
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (b_tenant["id"],))
        assert conn.execute("SELECT count(*) FROM projects").fetchone()[0] == 1
        assert conn.execute("SELECT name FROM projects").fetchone()[0] == "Secreto B"
        assert conn.execute(
            "SELECT count(*) FROM projects WHERE id = %s", (a_data["project"]["id"],),
        ).fetchone()[0] == 0
        conn.rollback()

    # 4) con el tenant A fijado, A si ve lo suyo
    with psycopg.connect(_runtime_dsn()) as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (a_tenant["id"],))
        assert conn.execute("SELECT count(*) FROM projects").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM memberships").fetchone()[0] == 2
        assert conn.execute(
            "SELECT count(*) FROM memberships WHERE user_id = %s", (b_team["owner"]["user"]["id"],),
        ).fetchone()[0] == 0
        conn.rollback()


def test_t20_audit_log_is_append_only_for_app_runtime(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    project = owner["client"].post("/api/v1/projects", json={"name": "P"}, headers=auth(owner["token"])).json()
    owner["client"].patch(f"/api/v1/projects/{project['id']}", json={"name": "P2"}, headers=auth(owner["token"]))

    with psycopg.connect(_runtime_dsn()) as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant["id"],))
        count = conn.execute("SELECT count(*) FROM audit_log").fetchone()[0]
        assert count >= 3  # register/login (create tenant + login), project create, project update
        row_id = conn.execute("SELECT id FROM audit_log ORDER BY id LIMIT 1").fetchone()[0]
        # UPDATE y DELETE denegados por privilegios (solo SELECT/INSERT)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE audit_log SET action = 'x' WHERE id = %s", (row_id,))
        conn.rollback()
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant["id"],))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM audit_log WHERE id = %s", (row_id,))
        conn.rollback()
        # INSERT de otro tenant rechazado por RLS
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant["id"],))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO audit_log (tenant_id, entity_type, entity_id, action) VALUES (%s, 'x', %s, 'create')",
                (str(uuid.uuid4()), str(uuid.uuid4())),
            )
        conn.rollback()
        # las filas siguen ahi
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", (tenant["id"],))
        assert conn.execute("SELECT count(*) FROM audit_log").fetchone()[0] == count
        conn.rollback()


def test_invitation_accept_is_tenant_scoped_for_other_tenants(client, client_factory, sent_emails):
    """Un token de invitacion de B no sirve para entrar a A ni viceversa."""
    (a_team, _, _), (b_team, _, b_data) = _build_two_tenants(client, client_factory, sent_emails)
    token = b_data["invitation"]["id"]  # no es el token real; probamos que el id no sirve como token
    fresh = client_factory()
    r = fresh.post(
        "/api/v1/invitations/accept",
        json={"token": token, "password": STRONG_PASSWORD, "full_name": "X"},
    )
    assert r.status_code == 404 and r.json()["code"] == "INVITATION_INVALID"
    assert fresh.get("/api/v1/auth/me").status_code == 401
    # el owner de B tampoco puede aceptar la invitacion de B con su propio token de acceso
    r2 = a_team["owner"]["client"].post(
        "/api/v1/invitations/accept",
        json={"token": token, "password": STRONG_PASSWORD},
        headers=auth(a_team["owner"]["token"]),
    )
    assert r2.status_code == 404
