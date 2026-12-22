"""Invitaciones: crear, listar, revocar, reenviar, preview y aceptar."""
from __future__ import annotations

import hashlib
import uuid

import psycopg

from tests.conftest import (
    SETTINGS,
    STRONG_PASSWORD,
    auth,
    invite_and_accept,
    register_ok,
    setup_team,
    token_from_accept_url,
)


def _migration_conn():
    url = SETTINGS.MIGRATION_DATABASE_URL.replace("postgresql+psycopg://", "postgresql://")
    return psycopg.connect(url, autocommit=True)


def test_invitation_lifecycle_new_user(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])

    created = owner["client"].post(
        "/api/v1/invitations",
        json={"email": "  Nueva.Persona@Example.COM ", "role": "member"},
        headers={**h, "X-Forwarded-Host": "evil.example", "X-Forwarded-For": "203.0.113.50"},
    )
    assert created.status_code == 201, created.text
    inv = created.json()
    assert inv["email"] == "nueva.persona@example.com"
    assert inv["role"] == "member" and inv["invited_by"] == owner["user"]["id"]
    assert set(inv) == {"id", "email", "role", "invited_by", "expires_at", "created_at"}  # ENV=test: sin dev_accept_url
    assert "token" not in created.text and "token_hash" not in created.text
    assert created.headers["Location"] == f"/api/v1/invitations/{inv['id']}"
    assert inv["expires_at"].endswith("Z")

    # email encolado en BackgroundTasks DESPUES del commit, con URL basada en APP_ORIGIN (SEC-IN-11)
    assert len(sent_emails.sent) == 1
    mail = sent_emails.sent[0]
    assert mail["to"] == "nueva.persona@example.com"
    assert mail["accept_url"].startswith(f"{SETTINGS.APP_ORIGIN.rstrip('/')}/invitations/accept?token=")
    assert "evil.example" not in mail["accept_url"]
    token = token_from_accept_url(mail["accept_url"])

    # en BD solo se guarda el hash SHA-256 del token
    with _migration_conn() as conn:
        row = conn.execute("SELECT token_hash FROM invitations WHERE id = %s", (inv["id"],)).fetchone()
        assert row[0] == hashlib.sha256(token.encode()).hexdigest()
        assert row[0] != token

    # duplicado pendiente (case-insensitive) -> 409
    dup = owner["client"].post(
        "/api/v1/invitations", json={"email": "NUEVA.PERSONA@example.com", "role": "viewer"}, headers=h,
    )
    assert dup.status_code == 409 and dup.json()["code"] == "INVITATION_ALREADY_PENDING"
    assert len(sent_emails.sent) == 1  # no se envio email

    # listado de pendientes
    listed = owner["client"].get("/api/v1/invitations", headers=h)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert "dev_accept_url" not in listed.json()["items"][0]
    assert "token" not in listed.text

    # preview publico
    preview = client_factory().get(f"/api/v1/invitations/preview?token={token}")
    assert preview.status_code == 200, preview.text
    p = preview.json()
    assert p["tenant_name"] == tenant["name"] and p["email"] == "nueva.persona@example.com"
    assert p["role"] == "member" and p["expires_at"].endswith("Z") and p["user_exists"] is False
    assert token not in preview.text

    # sin full_name (usuario nuevo) -> 422 con errors[]
    accepter = client_factory()
    no_name = accepter.post(
        "/api/v1/invitations/accept", json={"token": token, "password": STRONG_PASSWORD},
    )
    assert no_name.status_code == 422 and no_name.json()["code"] == "VALIDATION_ERROR"
    assert no_name.json()["errors"][0]["field"] == "full_name"
    # password debil -> 422 WEAK_PASSWORD
    weak = accepter.post(
        "/api/v1/invitations/accept", json={"token": token, "password": "password", "full_name": "Nueva"},
    )
    assert weak.status_code == 422 and weak.json()["code"] == "WEAK_PASSWORD"
    # la invitacion sigue disponible tras intentos fallidos
    assert client_factory().get(f"/api/v1/invitations/preview?token={token}").status_code == 200

    # aceptar correctamente
    ok = accepter.post(
        "/api/v1/invitations/accept",
        json={"token": token, "password": STRONG_PASSWORD, "full_name": "Nueva Persona"},
    )
    assert ok.status_code == 200, ok.text
    session = ok.json()
    assert session["status"] == "authenticated"
    assert session["tenant"]["id"] == tenant["id"] and session["role"] == "member"
    assert session["user"]["email"] == "nueva.persona@example.com"
    assert session["user"]["full_name"] == "Nueva Persona"
    assert accepter.cookies.get("rt")
    me = accepter.get("/api/v1/auth/me", headers=auth(session["access_token"]))
    assert me.status_code == 200 and me.json()["role"] == "member"

    # token usado -> preview y accept dan 404 INVITATION_INVALID
    assert client_factory().get(f"/api/v1/invitations/preview?token={token}").json()["code"] == "INVITATION_INVALID"
    reuse = client_factory().post(
        "/api/v1/invitations/accept",
        json={"token": token, "password": STRONG_PASSWORD, "full_name": "Otra"},
    )
    assert reuse.status_code == 404 and reuse.json()["code"] == "INVITATION_INVALID"

    # ya no esta pendiente
    assert owner["client"].get("/api/v1/invitations", headers=h).json()["total"] == 0
    # ya es miembro -> 409 ALREADY_MEMBER
    again = owner["client"].post(
        "/api/v1/invitations", json={"email": "nueva.persona@example.com", "role": "member"}, headers=h,
    )
    assert again.status_code == 409 and again.json()["code"] == "ALREADY_MEMBER"
    # aparece en /members
    members = owner["client"].get("/api/v1/members?limit=100", headers=h).json()
    assert any(m["email"] == "nueva.persona@example.com" and m["role"] == "member" for m in members["items"])


def test_invitation_existing_user_must_verify_password(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    # segundo tenant con su propio owner (usuario existente que sera invitado a Acme)
    other = client_factory()
    other_session = register_ok(other, email="beta.owner@example.com", full_name="Beta Owner", tenant_name="Beta")

    inv = owner["client"].post(
        "/api/v1/invitations", json={"email": "BETA.owner@example.com", "role": "viewer"},
        headers=auth(owner["token"]),
    )
    assert inv.status_code == 201, inv.text
    token = token_from_accept_url(sent_emails.sent[-1]["accept_url"])

    preview = client_factory().get(f"/api/v1/invitations/preview?token={token}").json()
    assert preview["user_exists"] is True and preview["email"] == "beta.owner@example.com"

    # password incorrecta -> 401 INVALID_CREDENTIALS; la invitacion sigue pendiente
    wrong = client_factory().post(
        "/api/v1/invitations/accept", json={"token": token, "password": "OtraPassword-999!"},
    )
    assert wrong.status_code == 401 and wrong.json()["code"] == "INVALID_CREDENTIALS"
    assert client_factory().get(f"/api/v1/invitations/preview?token={token}").status_code == 200
    # no se creo un usuario duplicado ni membership
    with _migration_conn() as conn:
        assert conn.execute(
            "SELECT count(*) FROM users WHERE lower(email) = 'beta.owner@example.com'",
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT count(*) FROM memberships WHERE tenant_id = %s", (tenant["id"],),
        ).fetchone()[0] == 1

    # password correcta -> se agrega membership (sin full_name obligatorio) y sesion en Acme
    ok = client_factory().post(
        "/api/v1/invitations/accept", json={"token": token, "password": STRONG_PASSWORD},
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["tenant"]["id"] == tenant["id"] and body["role"] == "viewer"
    assert body["user"]["id"] == other_session["user"]["id"]
    assert body["user"]["full_name"] == "Beta Owner"

    # el login ahora pide seleccion de tenant (2 memberships activas)
    fresh = client_factory()
    login = fresh.post("/api/v1/auth/login", json={"email": "beta.owner@example.com", "password": STRONG_PASSWORD})
    assert login.status_code == 200
    sel = login.json()
    assert sel["status"] == "tenant_selection_required"
    assert {t["slug"]: t["role"] for t in sel["tenants"]} == {"acme": "viewer", "beta": "owner"}


def test_invitation_resend_rotates_token(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])
    created = owner["client"].post(
        "/api/v1/invitations", json={"email": "resend@example.com", "role": "member"}, headers=h,
    ).json()
    old_token = token_from_accept_url(sent_emails.sent[-1]["accept_url"])
    old_exp = created["expires_at"]

    resent = owner["client"].post(f"/api/v1/invitations/{created['id']}/resend", headers=h)
    assert resent.status_code == 200, resent.text
    body = resent.json()
    assert body["id"] == created["id"]
    assert "token_hash" not in resent.text and "dev_accept_url" not in body
    assert body["expires_at"] >= old_exp
    new_token = token_from_accept_url(sent_emails.sent[-1]["accept_url"])
    assert new_token != old_token
    assert len(sent_emails.sent) == 2

    # el token viejo ya no sirve; el nuevo si
    assert client_factory().get(f"/api/v1/invitations/preview?token={old_token}").status_code == 404
    assert client_factory().get(f"/api/v1/invitations/preview?token={new_token}").status_code == 200

    # reenviar una invitacion inexistente -> 404
    missing = owner["client"].post(f"/api/v1/invitations/{uuid.uuid4()}/resend", headers=h)
    assert missing.status_code == 404 and missing.json()["code"] == "NOT_FOUND"


def test_invitation_revoke_and_reinvite(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])
    created = owner["client"].post(
        "/api/v1/invitations", json={"email": "revo@example.com", "role": "viewer"}, headers=h,
    ).json()
    token = token_from_accept_url(sent_emails.sent[-1]["accept_url"])

    # solo owner/admin ven y revocan invitaciones (member/viewer ya cubierto en T04)
    revoked = owner["client"].delete(f"/api/v1/invitations/{created['id']}", headers=h)
    assert revoked.status_code == 204 and revoked.content == b""
    assert owner["client"].delete(f"/api/v1/invitations/{created['id']}", headers=h).status_code == 404
    assert client_factory().get(f"/api/v1/invitations/preview?token={token}").status_code == 404
    accept = client_factory().post(
        "/api/v1/invitations/accept", json={"token": token, "password": STRONG_PASSWORD, "full_name": "Revo"},
    )
    assert accept.status_code == 404 and accept.json()["code"] == "INVITATION_INVALID"

    # se puede volver a invitar al mismo email tras revocar
    again = owner["client"].post(
        "/api/v1/invitations", json={"email": "revo@example.com", "role": "member"}, headers=h,
    )
    assert again.status_code == 201, again.text
    # hay auditoria de la invitacion creada y revocada
    audit = owner["client"].get("/api/v1/audit-log?entity_type=invitation&limit=100", headers=h).json()
    assert audit["total"] >= 3
    actions = {(e["action"], e["entity_id"]) for e in audit["items"]}
    assert ("invite", created["id"]) in actions
    assert ("invite", again.json()["id"]) in actions


def test_invitation_expired_token_is_invalid(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    h = auth(owner["token"])
    created = owner["client"].post(
        "/api/v1/invitations", json={"email": "expira@example.com", "role": "member"}, headers=h,
    ).json()
    token = token_from_accept_url(sent_emails.sent[-1]["accept_url"])
    with _migration_conn() as conn:
        conn.execute("UPDATE invitations SET expires_at = now() - interval '1 hour' WHERE id = %s", (created["id"],))

    preview = client_factory().get(f"/api/v1/invitations/preview?token={token}")
    assert preview.status_code == 404 and preview.json()["code"] == "INVITATION_INVALID"
    accept = client_factory().post(
        "/api/v1/invitations/accept", json={"token": token, "password": STRONG_PASSWORD, "full_name": "Tarde"},
    )
    assert accept.status_code == 404 and accept.json()["code"] == "INVITATION_INVALID"
    # no se creo usuario
    with _migration_conn() as conn:
        assert conn.execute("SELECT count(*) FROM users WHERE email = 'expira@example.com'").fetchone()[0] == 0
    # token basura / ausente
    junk = client_factory().get("/api/v1/invitations/preview?token=basura")
    assert junk.status_code == 404 and junk.json()["code"] == "INVITATION_INVALID"
    assert client_factory().get("/api/v1/invitations/preview").status_code == 422


def test_removed_member_can_be_reinvited_and_reactivated(client, client_factory, sent_emails):
    team, tenant = setup_team(client, client_factory, sent_emails, roles=("member",))
    owner, member = team["owner"], team["member"]
    h = auth(owner["token"])

    rm = owner["client"].delete(f"/api/v1/members/{member['user']['id']}", headers=h)
    assert rm.status_code == 204
    # mismo email se puede invitar de nuevo (ya no es miembro activo)
    inv = owner["client"].post(
        "/api/v1/invitations", json={"email": "owner.member@example.com", "role": "admin"}, headers=h,
    )
    assert inv.status_code == 201, inv.text
    token = token_from_accept_url(sent_emails.sent[-1]["accept_url"])
    preview = client_factory().get(f"/api/v1/invitations/preview?token={token}").json()
    assert preview["user_exists"] is True

    accept = client_factory().post(
        "/api/v1/invitations/accept", json={"token": token, "password": STRONG_PASSWORD},
    )
    assert accept.status_code == 200, accept.text
    body = accept.json()
    assert body["role"] == "admin" and body["tenant"]["id"] == tenant["id"]
    # el membership existente se reactiva con el nuevo rol (sin duplicarlo)
    with _migration_conn() as conn:
        rows = conn.execute(
            "SELECT role, status FROM memberships WHERE tenant_id = %s AND user_id = %s",
            (tenant["id"], member["user"]["id"]),
        ).fetchall()
        assert rows == [("admin", "active")]


def test_invitation_accept_audit_and_login_event(client, client_factory, sent_emails):
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    accepter = client_factory()
    session = invite_and_accept(
        client, owner["token"], accepter, sent_emails, email="audit.invite@example.com", role="member",
        full_name="Audit Invite",
    )
    assert session["role"] == "member"
    audit = owner["client"].get("/api/v1/audit-log?limit=100", headers=auth(owner["token"])).json()
    invite_entries = [e for e in audit["items"] if e["entity_type"] == "invitation" and e["action"] == "invite"]
    # crear invitacion (owner) + aceptarla (nuevo usuario)
    assert len(invite_entries) == 2
    accepted = next(e for e in invite_entries if e["actor_user_id"] == session["user"]["id"])
    assert accepted["changes"]["accepted_by"]["new"] == session["user"]["id"]
    # login auditado al aceptar (entity_type=session, action=login)
    logins = [e for e in audit["items"] if e["entity_type"] == "session" and e["action"] == "login"]
    assert any(e["actor_user_id"] == session["user"]["id"] for e in logins)


def test_invitation_emails_are_not_blocking_responses(client, client_factory, sent_emails, monkeypatch):
    """Un fallo del proveedor de email no rompe la creacion de la invitacion."""
    from app.routers import invitations as invitations_module

    class BoomSender:
        def send_invitation(self, *, to: str, accept_url: str, tenant_name: str) -> None:
            raise RuntimeError("smtp caido")

    monkeypatch.setattr(invitations_module, "email_sender", BoomSender())
    team, _ = setup_team(client, client_factory, sent_emails, roles=())
    owner = team["owner"]
    resp = owner["client"].post(
        "/api/v1/invitations", json={"email": "fallo.mail@example.com", "role": "member"},
        headers=auth(owner["token"]),
    )
    assert resp.status_code == 201, resp.text
    # la invitacion quedo persistida aunque el email fallara
    listed = owner["client"].get("/api/v1/invitations", headers=auth(owner["token"])).json()
    assert any(i["email"] == "fallo.mail@example.com" for i in listed["items"])
