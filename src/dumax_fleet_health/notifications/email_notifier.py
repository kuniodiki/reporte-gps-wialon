"""Notificación por correo, desacoplada y segura por defecto (dry-run).

En Fase 1, ``EMAIL_DRY_RUN=true`` impide cualquier envío real: solo se registra
lo que se enviaría. Nunca se registra la contraseña SMTP.
"""

from __future__ import annotations

import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from typing import Optional

from ..config import EmailConfig
from ..logging_config import get_logger
from ..models import RunResult

logger = get_logger("email")


@dataclass
class EmailResult:
    """Resultado del intento de notificación."""

    attempted: bool
    sent: bool
    reason: str
    subject: str


def build_subject(result: RunResult) -> str:
    """Construye el asunto según las métricas de la corrida."""
    return (
        f"[DUMAX] Salud de flota - {result.total_new_incidents} nuevas, "
        f"{result.total_critical} críticas y {result.total_recovered} recuperadas"
    )


def has_novelty(result: RunResult) -> bool:
    """True si hay algo que reportar (nuevas, recuperadas o críticas)."""
    return (
        result.total_new_incidents > 0
        or result.total_recovered > 0
        or result.total_critical > 0
    )


def send_notification(
    result: RunResult,
    config: EmailConfig,
    *,
    html_body: str,
    excel_path: Optional[Path] = None,
) -> EmailResult:
    """Envía (o simula) la notificación según la configuración.

    - No envía si no hay novedad, salvo ``always_send``.
    - En dry-run nunca abre conexión SMTP.
    - Adjunta el Excel solo en envío real.
    """
    subject = build_subject(result)

    if not has_novelty(result) and not config.always_send:
        msg = "Sin novedades; no se envía correo (EMAIL_ALWAYS_SEND=false)."
        logger.info(msg)
        return EmailResult(attempted=False, sent=False, reason=msg, subject=subject)

    sendable, reason = config.is_sendable()
    if not sendable:
        logger.info("Correo NO enviado (modo seguro): %s", reason)
        logger.info("Asunto que se habría usado: %s", subject)
        logger.info(
            "Destinatarios configurados: TO=%d, CC=%d",
            len(config.email_to),
            len(config.email_cc),
        )
        return EmailResult(attempted=False, sent=False, reason=reason or "no-sendable", subject=subject)

    try:
        message = _build_message(config, subject, html_body, excel_path)
        _deliver(config, message)
    except (smtplib.SMTPException, OSError) as exc:
        logger.error("Fallo al enviar correo: %s", exc)
        return EmailResult(attempted=True, sent=False, reason=str(exc), subject=subject)

    logger.info("Correo enviado correctamente. Asunto: %s", subject)
    return EmailResult(attempted=True, sent=True, reason="ok", subject=subject)


def _build_message(
    config: EmailConfig,
    subject: str,
    html_body: str,
    excel_path: Optional[Path],
) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = config.email_from
    message["To"] = ", ".join(config.email_to)
    if config.email_cc:
        message["Cc"] = ", ".join(config.email_cc)
    message.set_content(
        "Este correo requiere un cliente compatible con HTML para visualizarse."
    )
    message.add_alternative(html_body, subtype="html")

    if excel_path and excel_path.exists():
        data = excel_path.read_bytes()
        message.add_attachment(
            data,
            maintype="application",
            subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=excel_path.name,
        )
    return message


def _deliver(config: EmailConfig, message: EmailMessage) -> None:
    """Entrega el mensaje vía SMTP (SSL en 465, STARTTLS en otros puertos)."""
    if config.smtp_port == 465:
        with smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, timeout=30) as server:
            _login_and_send(server, config, message)
    else:
        with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=30) as server:
            server.starttls()
            _login_and_send(server, config, message)


def _login_and_send(
    server: smtplib.SMTP, config: EmailConfig, message: EmailMessage
) -> None:
    if config.smtp_user and config.smtp_password:
        server.login(config.smtp_user, config.smtp_password)
    recipients = list(config.email_to) + list(config.email_cc)
    server.send_message(message, to_addrs=recipients)
