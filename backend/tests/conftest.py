"""Fixtures de integracion: PostgreSQL real (app_runtime + RLS) y Redis real."""
from __future__ import annotations

import os
import sys
from urllib.parse import parse_qs, urlparse

# Ensure the backend package is importable when CI runs from repo root
_backend_dir = os.path.join(os.path.dirname(__file__), "..")
if _backend_dir not in sys.path:
    sys.path.insert(0, _backend_dir)

# Try to import a psycopg driver. Prefer psycopg2 (pure Python, no libpq).
# If neither is available, _PSYCOPG will be None and DB-dependent tests
# will skip the TRUNCATE cleanup (they'll still run, just without state reset).
try:
    import psycopg2  # noqa: F401
    _PSYCOPG = psycopg2
except ImportError:  # pragma: no cover
    _PSYCOPG = None  # type: ignore[assignment]

import pytest  # noqa: E402
import redis as redis_lib  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import redis_client  # noqa: E402 - imported after path fix

# ---------------------------------------------------------------------------
# Helper de URL: quita el driver psycopg2+ o psycopg+ para que psycopg2.connect
# funcione sin modificar usuario/contraseña/host/BD.
# ---------------------------------------------------------------------------

def _psycopg_url(url: str) -> str:
    """Convierte postgresql+psycopg2://... o postgresql+psycopg://... a postgresql://...
    para que psycopg2.connect() lo acepte directamente."""
    return url.replace("postgresql+psycopg2://", "postgresql://") \
        .replace("postgresql+psycopg://", "postgresql://")


# Configuración global de test (después de haber cargado los env vars).
from app.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import invitations as invitations_router  # noqa: E402

SETTINGS = get_settings()
STRONG_PASSWORD = "Correct-Horse-Battery-9!"


# ---------------------------------------------------------------------------
# Fixtures y helpers
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _clean_state():
    """Limpia tablas y Redis antes de cada test. Los tests usan la BD ya migrada."""
    if _PSYCOPG is not None:
        with _PSYCOPG.connect(_psycopg_url(SETTINGS.MIGRATION_DATABASE_URL or ""), autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "TRUNCATE TABLE audit_log, refresh_tokens, tasks, projects, invitations, "
                    "memberships, tenants, users RESTART IDENTITY CASCADE"
                )
    # Si _PSYCOPG es None, omitimos el TRUNCATE y confiamos en que los tests
    # no dependen de un estado de BD limpio entre sí (tests unitarios puros).
    redis_client.reset_client()
    try:
        redis_lib.Redis.from_url(SETTINGS.REDIS_URL).flushdb()
    except Exception:  # noqa: BLE001, S110
        pass
    yield
    redis_client.reset_client()


class RecordingEmailSender:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send_invitation(self, *, to: str, accept_url: str, tenant_name: str) -> None:
        self.sent.append({"to": to, "accept_url": accept_url, "tenant_name": tenant_name})


@pytest.fixture()
def sent_emails(monkeypatch) -> RecordingEmailSender:
    sender = RecordingEmailSender()
    monkeypatch.setattr(invitations_router, "email_sender", sender)
    return sender


@pytest.fixture()
def client() -> TestClient:
    with TestClient(app, base_url="http://localhost") as c:
        yield c


@pytest.fixture()
def client_factory():
    clients: list[TestClient] = []

    def _make() -> TestClient:
        c = TestClient(app, base_url="http://localhost")
        c.__enter__()
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


# ---------------------------------------------------------------------------
# Helpers de dominio para tests
# ---------------------------------------------------------------------------

def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def register(
    client: TestClient,
    *,
    email: str = "owner@example.com",
    password: str = STRONG_PASSWORD,
    full_name: str = "Owner Uno",
    tenant_name: str = "Acme",
):
    return client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": full_name, "tenant_name": tenant_name},
    )


def register_ok(client: TestClient, **kwargs) -> dict:
    resp = register(client, **kwargs)
    assert resp.status_code == 201, resp.text
    return resp.json()


def token_from_accept_url(accept_url: str) -> str:
    parsed = urlparse(accept_url)
    values = parse_qs(parsed.query).get("token")
    assert values, f"sin token en {accept_url}"
    return values[0]


def invite_and_accept(
    owner_client: TestClient,
    owner_token: str,
    new_client: TestClient,
    sent_emails: RecordingEmailSender,
    *,
    email: str,
    role: str = "member",
    password: str = STRONG_PASSWORD,
    full_name: str = "Miembro Nuevo",
) -> dict:
    """Invita (como owner) y acepta la invitacion con un cliente nuevo; devuelve AuthSuccess."""
    resp = owner_client.post(
        "/api/v1/invitations",
        json={"email": email, "role": role},
        headers=auth(owner_token),
    )
    assert resp.status_code == 201, resp.text
    token = token_from_accept_url(sent_emails.sent[-1]["accept_url"])
    accept = new_client.post(
        "/api/v1/invitations/accept",
        json={"token": token, "password": password, "full_name": full_name},
    )
    assert accept.status_code == 200, accept.text
    return accept.json()


def login_ok(client: TestClient, *, email: str, password: str = STRONG_PASSWORD) -> dict:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


def setup_team(
    client: TestClient,
    client_factory,
    sent_emails: RecordingEmailSender,
    *,
    roles: tuple[str, ...] = ("admin", "member", "viewer"),
    tenant_name: str = "Acme",
    owner_email: str = "owner@example.com",
) -> tuple[dict[str, dict], dict]:
    """Registra un owner e invita/acepta un usuario por rol.

    Devuelve (team, tenant) donde team[rol] = {client, token, user, session}.
    """
    owner_session = register_ok(client, email=owner_email, full_name="Owner", tenant_name=tenant_name)
    team: dict[str, dict] = {
        "owner": {
            "client": client,
            "token": owner_session["access_token"],
            "user": owner_session["user"],
            "session": owner_session,
        }
    }
    for role in roles:
        member_client = client_factory()
        session = invite_and_accept(
            client,
            owner_session["access_token"],
            member_client,
            sent_emails,
            email=f"{owner_email.split('@')[0]}.{role}@example.com",
            role=role,
            full_name=f"User {role.title()}",
        )
        team[role] = {
            "client": member_client,
            "token": session["access_token"],
            "user": session["user"],
            "session": session,
        }
    return team, owner_session["tenant"]