"""Comparación contra el historial y agregación de métricas.

Detecta, por unidad, las transiciones respecto al snapshot anterior y construye
los resúmenes por cliente y las métricas globales del ``RunResult``.

Distinción clave: una unidad AUSENTE (que ya no devuelve Wialon) NO es lo mismo
que una unidad OFFLINE; las ausentes se reportan por separado.
"""

from __future__ import annotations

from .config import ClassificationRules
from .history import PreviousState
from .logging_config import get_logger
from .models import ClientSummary, ProcessedUnit, ProcessingError, RunResult

logger = get_logger("comparisons")

# Mapa de nombre de estado -> atributo del resumen por cliente.
# Asume los nombres de estado por defecto (español) del archivo de reglas.
_STATUS_TO_SUMMARY_FIELD = {
    "OPERANDO": "operando",
    "PREVENTIVO": "preventivo",
    "ATENCION": "atencion",
    "CRITICO": "critico",
    "FUERA_DE_SERVICIO": "fuera_de_servicio",
    "SIN_HISTORIAL": "sin_historial",
}


def apply_comparisons(
    units: list[ProcessedUnit],
    previous_state: dict[int, PreviousState],
    rules: ClassificationRules,
) -> list[int]:
    """Rellena los campos de comparación de cada unidad. Devuelve IDs ausentes.

    Una unidad es "ausente" si estaba en el estado anterior pero ya no aparece en
    la flota OPERATIVA actual devuelta por Wialon.

    Solo la flota OPERATIVA (``not is_excluded``) participa en la comparación y en
    el historial. Las unidades excluidas (p. ej. partners como Partner Ejemplo)
    NUNCA generan incidencias, recuperaciones, escalamientos, reincidencias, días
    consecutivos, unidades nuevas ni ausencias.
    """
    online_status = rules.online_status
    operational = [u for u in units if not u.is_excluded]
    excluded_ids = {u.unit_id for u in units if u.is_excluded}
    current_ids = {u.unit_id for u in operational}

    for unit in operational:
        prev = previous_state.get(unit.unit_id)
        is_offline_now = unit.status != online_status

        if prev is None:
            unit.is_new_unit = True
            unit.previous_status = None
            unit.consecutive_offline_days = 1 if is_offline_now else 0
            continue

        was_online = prev.status == online_status
        unit.previous_status = prev.status
        unit.is_new_incident = was_online and is_offline_now
        unit.is_recovered = (not was_online) and (not is_offline_now)
        unit.is_escalated = unit.priority > prev.priority
        # Reincidencia: vuelve a fallar justo tras una recuperación previa.
        unit.is_recurrent = unit.is_new_incident and prev.is_recovered

        if is_offline_now:
            base = prev.consecutive_offline_days if not was_online else 0
            unit.consecutive_offline_days = base + 1
        else:
            unit.consecutive_offline_days = 0

    # Ausentes: estaban en el estado anterior pero ya no están en la flota
    # OPERATIVA actual. MIGRACIÓN: un artifact de historial anterior podía incluir
    # unidades partner (el estado viejo guardaba TODA la flota). Al cargarlo, esas
    # partner no deben reportarse como ausentes. Se filtra el estado previo contra
    # la flota operativa actual restando los IDs excluidos: las partner siguen
    # llegando de Wialon (ahora como excluidas), por lo que están en ``excluded_ids``
    # aunque no en ``current_ids``, y así quedan fuera del conteo de ausentes.
    missing_ids = sorted(set(previous_state.keys()) - current_ids - excluded_ids)
    if missing_ids:
        logger.info("%d unidades ausentes respecto al estado anterior.", len(missing_ids))
    return missing_ids


def build_client_summaries(
    units: list[ProcessedUnit], rules: ClassificationRules
) -> list[ClientSummary]:
    """Agrega las unidades por cliente."""
    summaries: dict[int, ClientSummary] = {}
    for unit in units:
        # Las unidades excluidas NO entran al resumen operativo por cliente; un
        # cliente totalmente excluido (p. ej. un partner) no genera fila aquí.
        if unit.is_excluded:
            continue

        summary = summaries.get(unit.client_id)
        if summary is None:
            summary = ClientSummary(
                client_id=unit.client_id,
                client_name=unit.client_name,
                account_name=unit.account_name,
            )
            summaries[unit.client_id] = summary

        summary.total_units += 1
        field = _STATUS_TO_SUMMARY_FIELD.get(unit.status)
        if field:
            setattr(summary, field, getattr(summary, field) + 1)
        if unit.is_new_incident:
            summary.nuevas_incidencias += 1
        if unit.is_recovered:
            summary.recuperadas += 1

    return sorted(summaries.values(), key=lambda s: s.total_units, reverse=True)


def assemble_run_result(
    *,
    units: list[ProcessedUnit],
    errors: list[ProcessingError],
    missing_ids: list[int],
    snapshot_date: str,
    generated_at_local: str,
    rules: ClassificationRules,
) -> RunResult:
    """Construye el ``RunResult`` con resúmenes y métricas globales."""
    summaries = build_client_summaries(units, rules)
    online_status = rules.online_status

    result = RunResult(
        snapshot_date=snapshot_date,
        generated_at_local=generated_at_local,
        units=units,
        client_summaries=summaries,
        errors=errors,
        missing_unit_ids=missing_ids,
        service_target_percent=rules.service_target_percent,
    )

    evaluated = [u for u in units if not u.is_excluded]
    result.total_units = len(units)
    result.total_excluded = sum(1 for u in units if u.is_excluded)
    result.total_operando = sum(1 for u in evaluated if u.status == online_status)
    result.total_incidents = sum(1 for u in evaluated if u.status != online_status)
    result.total_new_incidents = sum(1 for u in evaluated if u.is_new_incident)
    result.total_recovered = sum(1 for u in evaluated if u.is_recovered)
    result.total_critical = sum(1 for u in evaluated if u.priority >= 3)
    result.clients_below_target = sum(
        1
        for s in summaries
        if s.evaluated_units > 0 and s.service_percent < rules.service_target_percent
    )

    logger.info(
        "Métricas: %d evaluadas, %.1f%% servicio, %d nuevas, %d recuperadas, %d críticas.",
        result.evaluated_units,
        result.overall_service_percent,
        result.total_new_incidents,
        result.total_recovered,
        result.total_critical,
    )
    return result
