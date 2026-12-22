"""Prueba rapida de humo: registro, login, me, proyecto y tarea."""
from __future__ import annotations

from tests.conftest import STRONG_PASSWORD, auth, register_ok


def test_health_live(client):
    resp = client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert resp.headers["X-Request-Id"]


def test_register_login_me_and_crud(client):
    session = register_ok(client)
    assert session["status"] == "authenticated"
    assert session["role"] == "owner"
    assert session["token_type"] == "Bearer"
    assert session["expires_in"] == 900
    token = session["access_token"]

    me = client.get("/api/v1/auth/me", headers=auth(token))
    assert me.status_code == 200, me.text
    assert me.json()["role"] == "owner"
    assert "project:create" in me.json()["permissions"]

    project = client.post("/api/v1/projects", json={"name": "Web", "description": "Portal"}, headers=auth(token))
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]
    assert project.headers["Location"] == f"/api/v1/projects/{project_id}"

    task = client.post(
        f"/api/v1/projects/{project_id}/tasks",
        json={"title": "Diseñar landing", "priority": 3},
        headers=auth(token),
    )
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]
    assert task.json()["version"] == 1

    listed = client.get(f"/api/v1/projects/{project_id}/tasks", headers=auth(token))
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    patched = client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"version": 1, "status": "done"},
        headers=auth(token),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["version"] == 2
    assert patched.json()["status"] == "done"

    # Refresh con cookie + CSRF
    refreshed = client.post(
        "/api/v1/auth/refresh",
        headers={"X-Requested-With": "XMLHttpRequest", "Origin": "http://localhost:8000"},
    )
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["status"] == "authenticated"


def test_login_after_logout(client):
    register_ok(client)
    logout = client.post(
        "/api/v1/auth/logout",
        headers={"X-Requested-With": "XMLHttpRequest", "Origin": "http://localhost:8000"},
    )
    assert logout.status_code == 204
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": STRONG_PASSWORD},
    )
    assert login.status_code == 200, login.text
