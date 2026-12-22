"""Proyectos y tareas: CRUD, filtros, paginacion, concurrencia optimista, archivado."""
from __future__ import annotations

import uuid

from tests.conftest import auth, register_ok, setup_team


def _create_project(client, token, name="Web", description="Portal", expected=201):
    resp = client.post("/api/v1/projects", json={"name": name, "description": description}, headers=auth(token))
    assert resp.status_code == expected, resp.text
    return resp


def _create_task(client, token, project_id, expected=201, **fields):
    body = {"title": "Tarea", **fields}
    resp = client.post(f"/api/v1/projects/{project_id}/tasks", json=body, headers=auth(token))
    assert resp.status_code == expected, resp.text
    return resp


def test_project_crud_and_soft_delete(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails)
    owner = team["owner"]

    created = _create_project(owner["client"], owner["token"], name="  Portal Web  ", description="Desc")
    project = created.json()
    assert project["name"] == "Portal Web"
    assert project["status"] == "active"
    assert project["created_by"] == owner["user"]["id"]
    assert created.headers["Location"] == f"/api/v1/projects/{project['id']}"
    assert project["created_at"].endswith("Z")
    assert "deleted_at" not in project and "tenant_id" not in project

    # duplicado (solo activos no borrados)
    dup = _create_project(owner["client"], owner["token"], name="Portal Web", expected=409)
    assert dup.json()["code"] == "PROJECT_NAME_TAKEN"

    got = owner["client"].get(f"/api/v1/projects/{project['id']}", headers=auth(owner["token"]))
    assert got.status_code == 200 and got.json()["id"] == project["id"]

    # PATCH parcial: solo cambia lo enviado
    patched = owner["client"].patch(
        f"/api/v1/projects/{project['id']}", json={"description": None}, headers=auth(owner["token"]),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["description"] is None
    assert patched.json()["name"] == "Portal Web"

    # null explicito en campo no anulable -> 422
    bad_null = owner["client"].patch(
        f"/api/v1/projects/{project['id']}", json={"name": None}, headers=auth(owner["token"]),
    )
    assert bad_null.status_code == 422 and bad_null.json()["code"] == "VALIDATION_ERROR"

    # archivar y reactivar
    arch = owner["client"].patch(
        f"/api/v1/projects/{project['id']}", json={"status": "archived"}, headers=auth(owner["token"]),
    )
    assert arch.status_code == 200 and arch.json()["status"] == "archived"
    react = owner["client"].patch(
        f"/api/v1/projects/{project['id']}", json={"status": "active"}, headers=auth(owner["token"]),
    )
    assert react.status_code == 200 and react.json()["status"] == "active"

    # rename a nombre existente -> 409
    _create_project(owner["client"], owner["token"], name="Otro")
    rename = owner["client"].patch(
        f"/api/v1/projects/{project['id']}", json={"name": "Otro"}, headers=auth(owner["token"]),
    )
    assert rename.status_code == 409 and rename.json()["code"] == "PROJECT_NAME_TAKEN"

    # tarea dentro del proyecto
    task = _create_task(owner["client"], owner["token"], project["id"]).json()

    # soft delete
    deleted = owner["client"].delete(f"/api/v1/projects/{project['id']}", headers=auth(owner["token"]))
    assert deleted.status_code == 204 and deleted.content == b""
    assert owner["client"].get(
        f"/api/v1/projects/{project['id']}", headers=auth(owner["token"]),
    ).status_code == 404
    # sus tareas dejan de ser accesibles
    assert owner["client"].get(f"/api/v1/tasks/{task['id']}", headers=auth(owner["token"])).status_code == 404
    assert owner["client"].get(
        f"/api/v1/projects/{project['id']}/tasks", headers=auth(owner["token"]),
    ).status_code == 404
    # el nombre queda libre tras el borrado logico
    again = _create_project(owner["client"], owner["token"], name="Portal Web")
    assert again.status_code == 201
    # 404 de proyecto inexistente / uuid invalido
    missing = owner["client"].delete(f"/api/v1/projects/{uuid.uuid4()}", headers=auth(owner["token"]))
    assert missing.status_code == 404 and missing.json()["code"] == "NOT_FOUND"
    invalid = owner["client"].get("/api/v1/projects/no-es-uuid", headers=auth(owner["token"]))
    assert invalid.status_code == 422


def test_project_listing_filters_sort_and_pagination(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]

    for name, pid in (("Beta 100%", "b"), ("Alpha 1000", "a"), ("Gamma", "g")):
        _create_project(owner["client"], owner["token"], name=name, description=pid)

    lst = owner["client"].get("/api/v1/projects", headers=auth(owner["token"]))
    assert lst.status_code == 200
    page = lst.json()
    assert set(page) == {"items", "total", "limit", "offset"}
    assert page["total"] == 3 and page["limit"] == 25 and page["offset"] == 0
    # default sort = -created_at
    assert [p["name"] for p in page["items"]] == ["Gamma", "Alpha 1000", "Beta 100%"]

    asc = owner["client"].get("/api/v1/projects?sort=name", headers=auth(owner["token"])).json()
    assert [p["name"] for p in asc["items"]] == ["Alpha 1000", "Beta 100%", "Gamma"]
    desc = owner["client"].get("/api/v1/projects?sort=-name", headers=auth(owner["token"])).json()
    assert [p["name"] for p in desc["items"]] == ["Gamma", "Beta 100%", "Alpha 1000"]

    # q escapa % y _ (SEC-IN-05): "100%" literal no debe matchear "1000"
    q = owner["client"].get("/api/v1/projects?q=100%25", headers=auth(owner["token"])).json()
    assert [p["name"] for p in q["items"]] == ["Beta 100%"]
    q2 = owner["client"].get("/api/v1/projects?q=alpha", headers=auth(owner["token"])).json()
    assert [p["name"] for p in q2["items"]] == ["Alpha 1000"]

    # paginacion
    p1 = owner["client"].get("/api/v1/projects?limit=2&offset=0", headers=auth(owner["token"])).json()
    p2 = owner["client"].get("/api/v1/projects?limit=2&offset=2", headers=auth(owner["token"])).json()
    assert len(p1["items"]) == 2 and len(p2["items"]) == 1 and p1["total"] == 3

    # status filter
    owner["client"].patch(
        f"/api/v1/projects/{p1['items'][0]['id']}", json={"status": "archived"}, headers=auth(owner["token"]),
    )
    archived = owner["client"].get("/api/v1/projects?status=archived", headers=auth(owner["token"])).json()
    assert archived["total"] == 1 and archived["items"][0]["status"] == "archived"
    active = owner["client"].get("/api/v1/projects?status=active", headers=auth(owner["token"])).json()
    assert active["total"] == 2

    # limites y sort fuera de lista blanca -> 422
    for query in (
        "limit=0", "limit=101", "offset=-1", "offset=10001", "sort=id", "sort=name;DROP TABLE projects",
        "status=deleted", "q=" + "x" * 201,
    ):
        resp = owner["client"].get(f"/api/v1/projects?{query}", headers=auth(owner["token"]))
        assert resp.status_code == 422, (query, resp.text)
        assert resp.json()["code"] == "VALIDATION_ERROR"
        assert resp.json()["errors"]


def test_project_extras_and_validation_t03(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]

    for extra in (
        {"tenant_id": str(uuid.uuid4())},
        {"created_by": str(uuid.uuid4())},
        {"status": "active"},
        {"deleted_at": None},
    ):
        resp = owner["client"].post(
            "/api/v1/projects", json={"name": "X", **extra}, headers=auth(owner["token"]),
        )
        assert resp.status_code == 422, (extra, resp.text)
        assert resp.json()["code"] == "VALIDATION_ERROR"
        assert any(e["field"] in extra for e in resp.json()["errors"])

    too_long = owner["client"].post(
        "/api/v1/projects", json={"name": "x" * 151}, headers=auth(owner["token"]),
    )
    assert too_long.status_code == 422
    empty = owner["client"].post(
        "/api/v1/projects", json={"name": "   "}, headers=auth(owner["token"]),
    )
    assert empty.status_code == 422
    bad_desc = owner["client"].post(
        "/api/v1/projects", json={"name": "Ok", "description": "d" * 10001}, headers=auth(owner["token"]),
    )
    assert bad_desc.status_code == 422


def test_task_crud_validation_and_optimistic_concurrency(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=("member",))
    owner, member = team["owner"], team["member"]
    project_id = _create_project(owner["client"], owner["token"]).json()["id"]

    created = _create_task(
        owner["client"], owner["token"], project_id,
        title="  Diseñar API  ", description="detalle", priority=4, due_date="2026-12-31",
        assignee_id=member["user"]["id"],
    )
    task = created.json()
    assert created.headers["Location"] == f"/api/v1/tasks/{task['id']}"
    assert task["title"] == "Diseñar API"
    assert task["status"] == "todo" and task["priority"] == 4 and task["version"] == 1
    assert task["due_date"] == "2026-12-31" and task["assignee_id"] == member["user"]["id"]
    assert task["created_by"] == owner["user"]["id"]
    assert task["created_at"].endswith("Z") and task["updated_at"].endswith("Z")
    assert "deleted_at" not in task and "tenant_id" not in task

    # defaults
    default_task = _create_task(owner["client"], owner["token"], project_id, title="Default").json()
    assert default_task["status"] == "todo" and default_task["priority"] == 2
    assert default_task["description"] is None and default_task["assignee_id"] is None
    assert default_task["due_date"] is None

    # validaciones de body
    bad_payloads = [
        {"title": "x" * 201},
        {"title": "   "},
        {"title": "ok", "priority": 0},
        {"title": "ok", "priority": 5},
        {"title": "ok", "status": "doing"},
        {"title": "ok", "due_date": "31-12-2026"},
        {"title": "ok", "tenant_id": str(uuid.uuid4())},
        {"title": "ok", "created_by": str(uuid.uuid4())},
        {"title": "ok", "version": 9},
        {"title": "ok", "description": "d" * 10001},
    ]
    for payload in bad_payloads:
        resp = owner["client"].post(
            f"/api/v1/projects/{project_id}/tasks", json=payload, headers=auth(owner["token"]),
        )
        assert resp.status_code == 422, (payload, resp.text)
        assert resp.json()["code"] == "VALIDATION_ERROR"

    # PATCH exige version y al menos otro campo
    for payload in ({"status": "done"}, {"version": 1}, {"version": 1, "title": None}, {"version": 1, "priority": None}):
        resp = owner["client"].patch(f"/api/v1/tasks/{task['id']}", json=payload, headers=auth(owner["token"]))
        assert resp.status_code == 422, (payload, resp.text)

    # PATCH correcto: version + 1, updated_at cambia, due_date/assignee/description anulables
    p1 = owner["client"].patch(
        f"/api/v1/tasks/{task['id']}",
        json={"version": 1, "status": "in_progress", "assignee_id": None, "due_date": None, "description": None},
        headers=auth(owner["token"]),
    )
    assert p1.status_code == 200, p1.text
    t2 = p1.json()
    assert t2["version"] == 2 and t2["status"] == "in_progress"
    assert t2["assignee_id"] is None and t2["due_date"] is None and t2["description"] is None

    # version desactualizada -> 409 VERSION_CONFLICT con meta.current_version
    conflict = owner["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 1, "status": "done"}, headers=auth(owner["token"]),
    )
    assert conflict.status_code == 409
    body = conflict.json()
    assert body["code"] == "VERSION_CONFLICT" and body["meta"] == {"current_version": 2}
    assert conflict.headers["content-type"].startswith("application/problem+json")

    # la version actual sigue funcionando
    p2 = owner["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 2, "title": "Diseñar API v2"}, headers=auth(owner["token"]),
    )
    assert p2.status_code == 200 and p2.json()["version"] == 3 and p2.json()["title"] == "Diseñar API v2"

    # PATCH solo con campos iguales: no rompe, incrementa version (el UPDATE siempre corre)
    p3 = owner["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 3, "title": "Diseñar API v2"}, headers=auth(owner["token"]),
    )
    assert p3.status_code == 200 and p3.json()["version"] == 4

    # GET tarea y listado
    got = owner["client"].get(f"/api/v1/tasks/{task['id']}", headers=auth(owner["token"]))
    assert got.status_code == 200 and got.json()["version"] == 4
    listed = owner["client"].get(
        f"/api/v1/projects/{project_id}/tasks", headers=auth(owner["token"]),
    ).json()
    assert listed["total"] == 2

    # soft delete de tarea
    deleted = owner["client"].delete(f"/api/v1/tasks/{task['id']}", headers=auth(owner["token"]))
    assert deleted.status_code == 204
    assert owner["client"].get(f"/api/v1/tasks/{task['id']}", headers=auth(owner["token"])).status_code == 404
    assert owner["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 4, "status": "done"}, headers=auth(owner["token"]),
    ).status_code == 404
    listed = owner["client"].get(
        f"/api/v1/projects/{project_id}/tasks", headers=auth(owner["token"]),
    ).json()
    assert listed["total"] == 1


def test_task_filters_and_my_tasks(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=("member",))
    owner, member = team["owner"], team["member"]
    p1 = _create_project(owner["client"], owner["token"], name="P1").json()["id"]
    p2 = _create_project(owner["client"], owner["token"], name="P2").json()["id"]

    t_todo = _create_task(owner["client"], owner["token"], p1, title="Todo baja", priority=1,
                          due_date="2026-01-10").json()
    t_done = _create_task(owner["client"], owner["token"], p1, title="Done urgente", priority=4, status="done",
                          assignee_id=member["user"]["id"], due_date="2026-02-10").json()
    t_other = _create_task(owner["client"], owner["token"], p2, title="Otro proyecto", priority=2,
                           assignee_id=member["user"]["id"]).json()

    def _list(query: str):
        resp = owner["client"].get(f"/api/v1/projects/{p1}/tasks?{query}", headers=auth(owner["token"]))
        assert resp.status_code == 200, resp.text
        return resp.json()

    assert [t["id"] for t in _list("status=done")["items"]] == [t_done["id"]]
    assert [t["id"] for t in _list(f"assignee_id={member['user']['id']}")["items"]] == [t_done["id"]]
    assert [t["id"] for t in _list("priority=1")["items"]] == [t_todo["id"]]
    assert {t["id"] for t in _list("due_before=2026-01-31")["items"]} == {t_todo["id"]}
    assert [t["id"] for t in _list("q=urgente")["items"]] == [t_done["id"]]
    assert [t["id"] for t in _list("sort=priority")["items"]] == [t_todo["id"], t_done["id"]]
    assert [t["id"] for t in _list("sort=-priority")["items"]] == [t_done["id"], t_todo["id"]]
    assert [t["id"] for t in _list("sort=title")["items"]] == [t_done["id"], t_todo["id"]]

    for query in ("assignee_id=abc", "priority=0", "priority=9", "due_before=31-12-2026", "status=nope", "sort=version",
                  "limit=0", "limit=200"):
        resp = owner["client"].get(f"/api/v1/projects/{p1}/tasks?{query}", headers=auth(owner["token"]))
        assert resp.status_code == 422, (query, resp.text)

    # /tasks?assignee=me&status (todos los proyectos, excluye tareas de proyectos borrados)
    mine = member["client"].get("/api/v1/tasks?assignee=me", headers=auth(member["token"]))
    assert mine.status_code == 200, mine.text
    assert {t["id"] for t in mine.json()["items"]} == {t_done["id"], t_other["id"]}
    mine_done = member["client"].get("/api/v1/tasks?assignee=me&status=done", headers=auth(member["token"]))
    assert {t["id"] for t in mine_done.json()["items"]} == {t_done["id"]}
    # sin assignee=me devuelve todas las tareas del tenant
    all_tasks = owner["client"].get("/api/v1/tasks", headers=auth(owner["token"])).json()
    assert all_tasks["total"] == 3
    bad = owner["client"].get("/api/v1/tasks?assignee=otro", headers=auth(owner["token"]))
    assert bad.status_code == 422

    # al borrar el proyecto P2, sus tareas desaparecen de /tasks
    owner["client"].delete(f"/api/v1/projects/{p2}", headers=auth(owner["token"]))
    after = member["client"].get("/api/v1/tasks?assignee=me", headers=auth(member["token"])).json()
    assert {t["id"] for t in after["items"]} == {t_done["id"]}
    assert owner["client"].get(f"/api/v1/tasks/{t_other['id']}", headers=auth(owner["token"])).status_code == 404
    # y no se puede crear una tarea en el proyecto borrado
    _create_task(owner["client"], owner["token"], p2, title="Fantasma", expected=404)


def test_archived_project_blocks_task_writes(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=("member",))
    owner, member = team["owner"], team["member"]
    project_id = _create_project(owner["client"], owner["token"]).json()["id"]
    task = _create_task(owner["client"], owner["token"], project_id, title="Activa", assignee_id=member["user"]["id"]).json()

    arch = owner["client"].patch(
        f"/api/v1/projects/{project_id}", json={"status": "archived"}, headers=auth(owner["token"]),
    )
    assert arch.status_code == 200

    # crear tarea -> 409 PROJECT_ARCHIVED (aunque el usuario tenga permiso)
    conflict = _create_task(owner["client"], owner["token"], project_id, title="Nueva", expected=409)
    assert conflict.json()["code"] == "PROJECT_ARCHIVED"
    # actualizar tarea -> 409 PROJECT_ARCHIVED
    upd = member["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 1, "status": "done"}, headers=auth(member["token"]),
    )
    assert upd.status_code == 409 and upd.json()["code"] == "PROJECT_ARCHIVED"
    # lectura sigue funcionando
    assert member["client"].get(f"/api/v1/tasks/{task['id']}", headers=auth(member["token"])).status_code == 200
    # borrar tarea no esta bloqueado por archivado
    assert member["client"].delete(f"/api/v1/tasks/{task['id']}", headers=auth(member["token"])).status_code == 403

    # reactivar permite escribir de nuevo
    owner["client"].patch(
        f"/api/v1/projects/{project_id}", json={"status": "active"}, headers=auth(owner["token"]),
    )
    ok = member["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 1, "status": "done"}, headers=auth(member["token"]),
    )
    assert ok.status_code == 200 and ok.json()["version"] == 2


def test_assignee_must_be_active_member(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=("member", "viewer"))
    owner, member, viewer = team["owner"], team["member"], team["viewer"]
    project_id = _create_project(owner["client"], owner["token"]).json()["id"]

    # suspender al viewer -> ya no es asignable
    susp = owner["client"].patch(
        f"/api/v1/members/{viewer['user']['id']}", json={"status": "suspended"}, headers=auth(owner["token"]),
    )
    assert susp.status_code == 200, susp.text
    bad_create = _create_task(
        owner["client"], owner["token"], project_id, title="X", assignee_id=viewer["user"]["id"], expected=422,
    )
    assert bad_create.json()["code"] == "ASSIGNEE_NOT_ACTIVE"

    task = _create_task(owner["client"], owner["token"], project_id, title="Ok", assignee_id=member["user"]["id"]).json()
    bad_patch = member["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 1, "assignee_id": viewer["user"]["id"]},
        headers=auth(member["token"]),
    )
    assert bad_patch.status_code == 422 and bad_patch.json()["code"] == "ASSIGNEE_NOT_ACTIVE"
    # usuario inexistente -> mismo 422
    ghost = member["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 1, "assignee_id": str(uuid.uuid4())},
        headers=auth(member["token"]),
    )
    assert ghost.status_code == 422 and ghost.json()["code"] == "ASSIGNEE_NOT_ACTIVE"
    # desasignar (null) siempre se permite
    unassign = member["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 1, "assignee_id": None}, headers=auth(member["token"]),
    )
    assert unassign.status_code == 200 and unassign.json()["assignee_id"] is None and unassign.json()["version"] == 2
    # la version no cambio con los intentos fallidos; al desasignarse, el member
    # deja de cumplir la regla ABAC (no es creador ni asignado) -> 403
    denied = member["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 2, "status": "blocked"}, headers=auth(member["token"]),
    )
    assert denied.status_code == 403 and denied.json()["code"] == "FORBIDDEN"
    again = owner["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 2, "status": "blocked"}, headers=auth(owner["token"]),
    )
    assert again.status_code == 200 and again.json()["version"] == 3

    # un usuario de otro tenant tampoco es asignable
    other = client_factory()
    other_session = register_ok(other, email="ajeno@example.com", tenant_name="Ajeno")
    bad_foreign = owner["client"].patch(
        f"/api/v1/tasks/{task['id']}", json={"version": 3, "assignee_id": other_session["user"]["id"]},
        headers=auth(owner["token"]),
    )
    assert bad_foreign.status_code == 422 and bad_foreign.json()["code"] == "ASSIGNEE_NOT_ACTIVE"
