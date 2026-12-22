"""Envio de emails: interfaz EmailSender (Console en dev, SMTP en prod).

En la Semana 4 esta interfaz pasara a una cola sin cambiar los endpoints.
"""
from __future__ import annotations

import smtplib
from abc import ABC, abstractmethod
from email.message import EmailMessage
from urllib.parse import unquote, urlparse

import structlog

from .config import Settings, get_settings

log = structlog.get_logger("app.email")


class EmailSender(ABC):
    @abstractmethod
    def send_invitation(self, *, to: str, accept_url: str, tenant_name: str) -> None: ...


class ConsoleEmailSender(EmailSender):
    """ENV=dev: imprime el link de invitacion en stdout (sin exponer emails en logs)."""

    def send_invitation(self, *, to: str, accept_url: str, tenant_name: str) -> None:
        print(f"[email:console] Invitación a {tenant_name}: {accept_url}", flush=True)


class SmtpEmailSender(EmailSender):
    def __init__(self, smtp_url: str, sender: str) -> None:
        parsed = urlparse(smtp_url)
        if parsed.scheme not in ("smtp", "smtps") or not parsed.hostname:
            raise ValueError("SMTP_URL invalida")
        self.host = parsed.hostname
        self.port = parsed.port or (465 if parsed.scheme == "smtps" else 587)
        self.use_ssl = parsed.scheme == "smtps"
        self.username = unquote(parsed.username) if parsed.username else None
        self.password = unquote(parsed.password) if parsed.password else None
        self.sender = sender

    def send_invitation(self, *, to: str, accept_url: str, tenant_name: str) -> None:
        msg = EmailMessage()
        msg["Subject"] = f"Invitación a {tenant_name}"
        msg["From"] = self.sender
        msg["To"] = to
        msg.set_content(
            f"Te invitaron a unirte a {tenant_name}.\n\n"
            f"Acepta la invitación aquí: {accept_url}\n\n"
            "Si no esperabas este correo, puedes ignorarlo."
        )
        if self.use_ssl:
            with smtplib.SMTP_SSL(self.host, self.port, timeout=10) as server:
                if self.username:
                    server.login(self.username, self.password or "")
                server.send_message(msg)
        else:
            with smtplib.SMTP(self.host, self.port, timeout=10) as server:
                server.starttls()
                if self.username:
                    server.login(self.username, self.password or "")
                server.send_message(msg)


def build_email_sender(settings: Settings | None = None) -> EmailSender:
    settings = settings or get_settings()
    if settings.EMAIL_PROVIDER == "smtp":
        if not settings.SMTP_URL:
            raise ValueError("SMTP_URL es obligatorio con EMAIL_PROVIDER=smtp")
        return SmtpEmailSender(settings.SMTP_URL, settings.EMAIL_FROM)
    return ConsoleEmailSender()


def send_invitation_task(sender: EmailSender, *, to: str, accept_url: str, tenant_name: str) -> None:
    """Tarea en BackgroundTasks: un fallo se registra y no afecta la respuesta."""
    try:
        sender.send_invitation(to=to, accept_url=accept_url, tenant_name=tenant_name)
        log.info("email.invitation.sent", provider=type(sender).__name__)
    except Exception as exc:  # noqa: BLE001
        log.error("email.invitation.failed", error_type=type(exc).__name__)
