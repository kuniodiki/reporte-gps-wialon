"""Clasificación operativa de unidades según reglas configurables.

Sin números mágicos: todos los umbrales provienen de ``ClassificationRules``
(cargadas desde YAML). La fase de comparación contra el historial se hace
después, en ``comparisons.py``.
"""

from __future__ import annotations

from typing import Optional
from zoneinfo import ZoneInfo

from .config import (
    DEFAULT_LIFECYCLE_POLICY,
    ClassificationRules,
    DeviceLifecyclePolicy,
    Exclusions,
    normalize_name,
)
from .logging_config import get_logger
from .models import ProcessedUnit, RawUnit
from .normalization import local_str, utc_iso

logger = get_logger("classification")


def classify_status(
    offline_hours: Optional[float], rules: ClassificationRules
) -> tuple[str, int]:
    """Devuelve (estado, prioridad) para unas horas offline dadas.

    ``offline_hours is None`` significa que la unidad nunca transmitió.
    """
    if offline_hours is None:
        return rules.never_transmitted_status, rules.never_transmitted_priority

    for rule in rules.states:
        lower_ok = offline_hours >= rule.min_hours
        upper_ok = rule.max_hours is None or offline_hours < rule.max_hours
        if lower_ok and upper_ok:
            return rule.status, rule.priority

    # Si ninguna regla aplica (configuración con huecos), usar la más severa.
    most_severe = max(rules.states, key=lambda r: r.priority)
    logger.warning(
        "offline_hours=%.2f no cayó en ningún tramo; se asigna %s.",
        offline_hours,
        most_severe.status,
    )
    return most_severe.status, most_severe.priority


def check_exclusion(
    raw: RawUnit, exclusions: Exclusions
) -> tuple[bool, Optional[str]]:
    """Determina si una unidad está excluida y por qué motivo.

    Orden de evaluación: cliente por ID de recurso (bact), cliente por nombre exacto
    normalizado, unit_id, uid, nombre de unidad exacto.
    """
    client_key = str(raw.client_id)
    if client_key in exclusions.clients:
        entry = exclusions.clients[client_key]
        return True, f"Cliente excluido: {entry.reason}"

    # Defensa secundaria: coincidencia EXACTA del nombre de cliente (normalizado).
    name_key = normalize_name(raw.client_name)
    if name_key in exclusions.client_names:
        entry = exclusions.client_names[name_key]
        return True, f"Cliente excluido: {entry.reason}"

    unit_key = str(raw.unit_id)
    if unit_key in exclusions.unit_ids:
        return True, f"Unidad excluida (ID): {exclusions.unit_ids[unit_key].reason}"

    if raw.uid in exclusions.unit_uids:
        return True, f"Unidad excluida (UID): {exclusions.unit_uids[raw.uid].reason}"

    if raw.unit_name in exclusions.unit_names:
        return True, f"Unidad excluida (nombre): {exclusions.unit_names[raw.unit_name].reason}"

    return False, None


def _offline_hours(last_ts: Optional[int], now_ts: int) -> Optional[float]:
    """Horas desde la última transmisión; None si nunca transmitió."""
    if not last_ts or last_ts <= 0:
        return None
    diff = now_ts - last_ts
    if diff < 0:
        diff = 0  # reloj del servidor adelantado; tratar como recién visto
    return round(diff / 3600, 1)


def process_units(
    raw_units: list[RawUnit],
    rules: ClassificationRules,
    exclusions: Exclusions,
    *,
    now_ts: int,
    tz: ZoneInfo,
    snapshot_date: str,
    device_lifecycle: Optional[DeviceLifecyclePolicy] = None,
) -> list[ProcessedUnit]:
    """Clasifica cada ``RawUnit`` y produce ``ProcessedUnit`` (sin comparación).

    El estado OPERATIVO (conectividad) y el estado del HARDWARE (vigencia) se
    determinan por separado: el primero según las horas offline, el segundo según
    la política empresarial de DUMAX sobre el tipo de dispositivo. Estar offline
    NUNCA implica obsolescencia del hardware.
    """
    lifecycle = device_lifecycle or DEFAULT_LIFECYCLE_POLICY
    processed: list[ProcessedUnit] = []
    for raw in raw_units:
        offline_hours = _offline_hours(raw.last_message_ts, now_ts)
        status, priority = classify_status(offline_hours, rules)
        is_excluded, reason = check_exclusion(raw, exclusions)
        days_offline = int(offline_hours // 24) if offline_hours is not None else None
        hw_rule = lifecycle.classify(raw.device_type_name)

        processed.append(
            ProcessedUnit(
                unit_id=raw.unit_id,
                unit_name=raw.unit_name,
                uid=raw.uid,
                client_id=raw.client_id,
                client_name=raw.client_name,
                account_name=raw.account_name,
                creator_id=raw.creator_id,
                last_message_utc=utc_iso(raw.last_message_ts),
                last_message_local=local_str(raw.last_message_ts, tz),
                offline_hours=offline_hours,
                days_offline=days_offline,
                status=status,
                priority=priority,
                device_type_id=raw.device_type_id,
                device_type_name=raw.device_type_name,
                device_lifecycle_status=hw_rule.lifecycle_status,
                device_recommended_action=hw_rule.recommended_action,
                device_lifecycle_reason=hw_rule.reason,
                is_excluded=is_excluded,
                exclusion_reason=reason,
                snapshot_date=snapshot_date,
            )
        )
    return processed
