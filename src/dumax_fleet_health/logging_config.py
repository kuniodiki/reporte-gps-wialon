"""Configuración de logging estructurado para toda la aplicación.

Reglas de seguridad:
- Nunca registrar el token de Wialon ni el ``sid`` de sesión.
- Usar ``logging`` en lugar de ``print`` disperso.
"""

from __future__ import annotations

import logging
import sys

_CONFIGURED = False

#: Cadenas que NUNCA deben aparecer en los logs. El filtro las redacta.
_SECRET_ENV_KEYS = ("WIALON_TOKEN", "SMTP_PASSWORD")


class _RedactingFilter(logging.Filter):
    """Filtro defensivo que redacta secretos conocidos del texto del log."""

    def __init__(self, secrets: list[str]) -> None:
        super().__init__()
        self._secrets = [s for s in secrets if s]

    def filter(self, record: logging.LogRecord) -> bool:
        if self._secrets:
            message = record.getMessage()
            redacted = message
            for secret in self._secrets:
                if secret and secret in redacted:
                    redacted = redacted.replace(secret, "[REDACTED]")
            if redacted != message:
                record.msg = redacted
                record.args = ()
        return True


def configure_logging(level: str = "INFO", *, secrets: list[str] | None = None) -> None:
    """Configura el logging raíz una sola vez.

    Args:
        level: Nivel de logging textual (DEBUG, INFO, WARNING, ERROR).
        secrets: Valores concretos a redactar de cualquier mensaje (p. ej. el
            token real, si estuviera disponible), como defensa en profundidad.
    """
    global _CONFIGURED
    if _CONFIGURED:
        return

    numeric_level = getattr(logging, level.upper(), logging.INFO)
    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    handler.addFilter(_RedactingFilter(secrets or []))

    root = logging.getLogger()
    root.setLevel(numeric_level)
    root.handlers.clear()
    root.addHandler(handler)
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    """Devuelve un logger con el nombre dado (namespace del paquete)."""
    return logging.getLogger(f"dumax_fleet_health.{name}")
