"""Carga y validación de configuración (entorno + YAML).

Fuente de verdad:
- Reglas de clasificación y objetivo de servicio: ``config/reglas.yml`` (YAML).
- Exclusiones: ``config/exclusiones.yml`` (YAML).
- Secretos y parámetros de ejecución: variables de entorno (.env / GitHub Secrets).

Si los YAML reales no existen, se usan los ``*.example.yml`` como respaldo,
de modo que el sistema corre "de fábrica" sin configuración local.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv

from .logging_config import get_logger

logger = get_logger("config")

# Raíz del repositorio (este archivo está en src/dumax_fleet_health/).
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class ConfigError(Exception):
    """Error de configuración inválida o faltante."""


# --------------------------------------------------------------------------- #
# Reglas de clasificación
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class StateRule:
    """Un tramo de clasificación por horas offline."""

    status: str
    min_hours: float
    max_hours: Optional[float]  # None = sin tope superior
    priority: int


@dataclass(frozen=True)
class ClassificationRules:
    """Reglas completas de clasificación operativa."""

    states: tuple[StateRule, ...]
    never_transmitted_status: str
    never_transmitted_priority: int
    online_status: str
    service_target_percent: float


def _resolve_config_path(configured: str, example_name: str) -> Path:
    """Devuelve la ruta real si existe; si no, cae al ``*.example.yml``."""
    candidate = (PROJECT_ROOT / configured) if not Path(configured).is_absolute() else Path(configured)
    if candidate.exists():
        return candidate
    example = PROJECT_ROOT / "config" / example_name
    logger.warning(
        "No se encontró %s; usando respaldo %s", candidate, example.name
    )
    if not example.exists():
        raise ConfigError(
            f"No existe ni {candidate} ni el respaldo {example}."
        )
    return example


def load_rules(path: str) -> ClassificationRules:
    """Carga y valida las reglas de clasificación desde YAML."""
    resolved = _resolve_config_path(path, "reglas.example.yml")
    data = yaml.safe_load(resolved.read_text(encoding="utf-8")) or {}

    classification = data.get("classification")
    if not isinstance(classification, dict):
        raise ConfigError(f"'classification' ausente o inválido en {resolved}")

    raw_states = classification.get("states")
    if not isinstance(raw_states, list) or not raw_states:
        raise ConfigError(f"'classification.states' debe ser una lista no vacía en {resolved}")

    states: list[StateRule] = []
    for item in raw_states:
        try:
            status = str(item["status"])
            min_hours = float(item["min_hours"])
            max_raw = item.get("max_hours")
            max_hours = None if max_raw is None else float(max_raw)
            priority = int(item["priority"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"Estado mal definido en {resolved}: {item!r} ({exc})") from exc
        if max_hours is not None and max_hours <= min_hours:
            raise ConfigError(
                f"max_hours ({max_hours}) debe ser > min_hours ({min_hours}) en estado {status}"
            )
        states.append(StateRule(status, min_hours, max_hours, priority))

    # Ordenar por límite inferior para una evaluación determinista.
    states.sort(key=lambda s: s.min_hours)

    never_status = str(classification.get("never_transmitted_status", "SIN_HISTORIAL"))
    never_priority = int(classification.get("never_transmitted_priority", 99))
    online_status = str(classification.get("online_status", "OPERANDO"))

    service_target = float(data.get("service_target_percent", 95))
    # Permitir override por entorno (opcional).
    env_target = os.environ.get("SERVICE_TARGET_PERCENT")
    if env_target:
        try:
            service_target = float(env_target)
        except ValueError:
            logger.warning("SERVICE_TARGET_PERCENT inválido (%r); se ignora.", env_target)

    return ClassificationRules(
        states=tuple(states),
        never_transmitted_status=never_status,
        never_transmitted_priority=never_priority,
        online_status=online_status,
        service_target_percent=service_target,
    )


# --------------------------------------------------------------------------- #
# Política de vigencia del hardware (device lifecycle)
# --------------------------------------------------------------------------- #
#: Valores permitidos para la clasificación de vigencia y la acción recomendada.
LIFECYCLE_STATUSES = ("VIGENTE", "POR_REVISAR", "OBSOLETO", "DESCONOCIDO")
LIFECYCLE_ACTIONS = ("CONSERVAR", "REVISAR", "RENOVAR", "VALIDAR_MODELO")


@dataclass(frozen=True)
class LifecycleRule:
    """Clasificación de vigencia/renovación de un tipo de dispositivo."""

    lifecycle_status: str
    recommended_action: str
    reason: str


@dataclass(frozen=True)
class DeviceLifecyclePolicy:
    """Política empresarial de vigencia del hardware definida por DUMAX.

    Mapea cada nombre de tipo de dispositivo (Device type) a su clasificación.
    El sistema NUNCA infiere obsolescencia: lo no clasificado cae en ``default``.
    """

    default: LifecycleRule
    by_type: dict[str, LifecycleRule]  # claves normalizadas a minúsculas

    def classify(self, device_type_name: Optional[str]) -> LifecycleRule:
        """Devuelve la regla de vigencia para un tipo de dispositivo.

        La conectividad NO interviene: solo el nombre del hardware. Un tipo no
        configurado (incluido ``DESCONOCIDO``) usa la regla por defecto.
        """
        if device_type_name:
            rule = self.by_type.get(device_type_name.strip().lower())
            if rule is not None:
                return rule
        return self.default


#: Política mínima usada cuando no se carga ninguna configuración (todo por revisar).
DEFAULT_LIFECYCLE_POLICY = DeviceLifecyclePolicy(
    default=LifecycleRule(
        lifecycle_status="POR_REVISAR",
        recommended_action="VALIDAR_MODELO",
        reason="Tipo de dispositivo todavía no clasificado por DUMAX",
    ),
    by_type={},
)


def _parse_lifecycle_rule(raw: object, where: str) -> LifecycleRule:
    if not isinstance(raw, dict):
        raise ConfigError(f"Regla de ciclo de vida inválida en {where}: {raw!r}")
    status = str(raw.get("lifecycle_status", "")).strip()
    action = str(raw.get("recommended_action", "")).strip()
    reason = str(raw.get("reason", "")).strip()
    if status not in LIFECYCLE_STATUSES:
        raise ConfigError(
            f"lifecycle_status inválido en {where}: {status!r}. "
            f"Permitidos: {', '.join(LIFECYCLE_STATUSES)}"
        )
    if action not in LIFECYCLE_ACTIONS:
        raise ConfigError(
            f"recommended_action inválida en {where}: {action!r}. "
            f"Permitidas: {', '.join(LIFECYCLE_ACTIONS)}"
        )
    return LifecycleRule(status, action, reason)


def load_device_lifecycle(path: str) -> DeviceLifecyclePolicy:
    """Carga y valida la política de vigencia del hardware desde YAML."""
    resolved = _resolve_config_path(path, "device_lifecycle.example.yml")
    data = yaml.safe_load(resolved.read_text(encoding="utf-8")) or {}

    default_raw = data.get("default")
    if default_raw is None:
        default = DEFAULT_LIFECYCLE_POLICY.default
    else:
        default = _parse_lifecycle_rule(default_raw, f"{resolved} (default)")

    by_type: dict[str, LifecycleRule] = {}
    raw_types = data.get("device_types") or {}
    if not isinstance(raw_types, dict):
        raise ConfigError(f"'device_types' debe ser un mapa en {resolved}")
    for name, rule_raw in raw_types.items():
        key = str(name).strip().lower()
        by_type[key] = _parse_lifecycle_rule(rule_raw, f"{resolved} ['{name}']")

    return DeviceLifecyclePolicy(default=default, by_type=by_type)


# --------------------------------------------------------------------------- #
# Exclusiones
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ExclusionEntry:
    """Una regla de exclusión individual."""

    identifier: str  # se compara como texto para uniformidad
    reason: str
    expires: Optional[date]
    comment: Optional[str]

    def is_active(self, today: date) -> bool:
        """True si la exclusión sigue vigente en la fecha dada."""
        if self.expires is None:
            return True
        return today <= self.expires


def normalize_name(value: object) -> str:
    """Normaliza un nombre para comparación EXACTA (sin substring ambiguo).

    Colapsa espacios y aplica casefold; así "Partner  Ejemplo" y "Partner Ejemplo"
    coinciden, pero NO coincide un substring dentro de otro nombre.
    """
    return " ".join(str(value).split()).casefold()


@dataclass
class Exclusions:
    """Conjunto de exclusiones por tipo, ya filtradas por vigencia."""

    clients: dict[str, ExclusionEntry] = field(default_factory=dict)
    # client_names: claves NORMALIZADAS (normalize_name) para coincidencia exacta.
    client_names: dict[str, ExclusionEntry] = field(default_factory=dict)
    unit_ids: dict[str, ExclusionEntry] = field(default_factory=dict)
    unit_uids: dict[str, ExclusionEntry] = field(default_factory=dict)
    unit_names: dict[str, ExclusionEntry] = field(default_factory=dict)


def _parse_exclusion_section(raw: object, today: date) -> dict[str, ExclusionEntry]:
    """Convierte una sección YAML en un dict {identificador: ExclusionEntry}."""
    result: dict[str, ExclusionEntry] = {}
    if not raw:
        return result
    if not isinstance(raw, list):
        raise ConfigError(f"Sección de exclusión inválida (se esperaba lista): {raw!r}")
    for item in raw:
        if not isinstance(item, dict) or "id" not in item:
            raise ConfigError(f"Entrada de exclusión inválida: {item!r}")
        identifier = str(item["id"])
        expires_raw = item.get("expires")
        expires: Optional[date] = None
        if expires_raw:
            if isinstance(expires_raw, date):
                expires = expires_raw
            else:
                try:
                    expires = date.fromisoformat(str(expires_raw))
                except ValueError as exc:
                    raise ConfigError(f"Fecha 'expires' inválida en {item!r}: {exc}") from exc
        entry = ExclusionEntry(
            identifier=identifier,
            reason=str(item.get("reason", "")),
            expires=expires,
            comment=item.get("comment"),
        )
        if entry.is_active(today):
            result[identifier] = entry
        else:
            logger.info("Exclusión vencida ignorada: %s (venció %s)", identifier, expires)
    return result


def load_exclusions(path: str, *, today: Optional[date] = None) -> Exclusions:
    """Carga y valida las exclusiones desde YAML, filtrando las vencidas."""
    today = today or date.today()
    resolved = _resolve_config_path(path, "exclusiones.example.yml")
    data = yaml.safe_load(resolved.read_text(encoding="utf-8")) or {}
    # client_names se indexa por nombre NORMALIZADO para coincidencia exacta.
    raw_client_names = _parse_exclusion_section(data.get("client_names"), today)
    client_names = {normalize_name(k): v for k, v in raw_client_names.items()}
    return Exclusions(
        clients=_parse_exclusion_section(data.get("clients"), today),
        client_names=client_names,
        unit_ids=_parse_exclusion_section(data.get("unit_ids"), today),
        unit_uids=_parse_exclusion_section(data.get("unit_uids"), today),
        unit_names=_parse_exclusion_section(data.get("unit_names"), today),
    )


# --------------------------------------------------------------------------- #
# Configuración de correo
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class EmailConfig:
    """Parámetros de notificación por correo."""

    dry_run: bool
    always_send: bool
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    email_from: str
    email_to: tuple[str, ...]
    email_cc: tuple[str, ...]

    def is_sendable(self) -> tuple[bool, Optional[str]]:
        """Valida si hay datos suficientes para un envío real."""
        if self.dry_run:
            return False, "EMAIL_DRY_RUN=true"
        missing = []
        if not self.smtp_host:
            missing.append("SMTP_HOST")
        if not self.email_from:
            missing.append("EMAIL_FROM")
        if not self.email_to:
            missing.append("EMAIL_TO")
        if missing:
            return False, f"Faltan variables: {', '.join(missing)}"
        return True, None


def _split_emails(value: str) -> tuple[str, ...]:
    """Divide una lista de correos separada por comas o punto y coma."""
    if not value:
        return ()
    parts = [p.strip() for chunk in value.split(";") for p in chunk.split(",")]
    return tuple(p for p in parts if p)


# --------------------------------------------------------------------------- #
# Configuración global de la aplicación
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class AppConfig:
    """Configuración resuelta de la aplicación."""

    wialon_token: Optional[str]
    wialon_host: str
    timezone: str
    rules_path: str
    exclusions_path: str
    device_lifecycle_path: str
    mock: bool
    log_level: str
    email: EmailConfig
    github_run_url: Optional[str]


def _env_bool(key: str, default: bool = False) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "si", "sí"}


def load_config(*, require_token: Optional[bool] = None) -> AppConfig:
    """Carga la configuración global desde el entorno.

    Args:
        require_token: Si es True, exige WIALON_TOKEN. Si es None, se exige
            salvo que MOCK=true.

    Raises:
        ConfigError: si falta una variable obligatoria.
    """
    # load_dotenv no sobreescribe variables ya presentes (p. ej. en GitHub Actions).
    load_dotenv(PROJECT_ROOT / ".env", override=False)

    mock = _env_bool("MOCK", default=False)
    token = os.environ.get("WIALON_TOKEN") or None

    must_have_token = (not mock) if require_token is None else require_token
    if must_have_token and not token:
        raise ConfigError(
            "Falta WIALON_TOKEN. Define la variable de entorno o usa MOCK=true para "
            "una corrida con datos de ejemplo."
        )

    email = EmailConfig(
        dry_run=_env_bool("EMAIL_DRY_RUN", default=True),
        always_send=_env_bool("EMAIL_ALWAYS_SEND", default=False),
        smtp_host=os.environ.get("SMTP_HOST", ""),
        smtp_port=int(os.environ.get("SMTP_PORT", "587") or "587"),
        smtp_user=os.environ.get("SMTP_USER", ""),
        smtp_password=os.environ.get("SMTP_PASSWORD", ""),
        email_from=os.environ.get("EMAIL_FROM", ""),
        email_to=_split_emails(os.environ.get("EMAIL_TO", "")),
        email_cc=_split_emails(os.environ.get("EMAIL_CC", "")),
    )

    return AppConfig(
        wialon_token=token,
        wialon_host=os.environ.get(
            "WIALON_HOST", "https://hst-api.wialon.com/wialon/ajax.html"
        ),
        timezone=os.environ.get("APP_TIMEZONE", "America/Mexico_City"),
        rules_path=os.environ.get("RULES_CONFIG_PATH", "config/reglas.yml"),
        exclusions_path=os.environ.get("EXCLUSIONS_CONFIG_PATH", "config/exclusiones.yml"),
        device_lifecycle_path=os.environ.get(
            "DEVICE_LIFECYCLE_CONFIG_PATH", "config/device_lifecycle.yml"
        ),
        mock=mock,
        log_level=os.environ.get("LOG_LEVEL", "INFO"),
        email=email,
        github_run_url=os.environ.get("GITHUB_RUN_URL") or None,
    )
