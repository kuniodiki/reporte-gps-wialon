"""Utilidades compartidas por los generadores de reportes."""

from __future__ import annotations

from collections import OrderedDict

from ..models import ProcessedUnit, RunResult

# Severidad relativa del estado del hardware (mayor = más urgente de atender).
_HW_SEVERITY = {
    "OBSOLETO": 3,
    "POR_REVISAR": 2,
    "DESCONOCIDO": 1,
    "VIGENTE": 0,
}


def sort_units_by_severity(units: list[ProcessedUnit]) -> list[ProcessedUnit]:
    """Ordena por prioridad descendente y luego por horas offline descendente."""
    return sorted(
        units,
        key=lambda u: (u.priority, u.offline_hours or 0.0),
        reverse=True,
    )


def sort_units_for_attention(units: list[ProcessedUnit]) -> list[ProcessedUnit]:
    """Orden operativo de las unidades que requieren atención.

    Criterio (en orden): prioridad desc, severidad/horas offline desc, estado del
    hardware desc, cliente asc, nombre de unidad asc.
    """
    return sorted(
        units,
        key=lambda u: (
            -u.priority,
            -(u.offline_hours or 0.0),
            -_HW_SEVERITY.get(u.device_lifecycle_status, 0),
            (u.client_name or "").lower(),
            (u.unit_name or "").lower(),
        ),
    )


def evaluated_units(result: RunResult) -> list[ProcessedUnit]:
    """Unidades no excluidas."""
    return [u for u in result.units if not u.is_excluded]


def incident_units(result: RunResult) -> list[ProcessedUnit]:
    """Unidades evaluadas que no están OPERANDO (requieren atención)."""
    return [u for u in evaluated_units(result) if u.priority > 0]


def new_incident_units(result: RunResult) -> list[ProcessedUnit]:
    return [u for u in evaluated_units(result) if u.is_new_incident]


def recovered_units(result: RunResult) -> list[ProcessedUnit]:
    return [u for u in evaluated_units(result) if u.is_recovered]


def critical_units(result: RunResult) -> list[ProcessedUnit]:
    """CRITICO y FUERA_DE_SERVICIO (prioridad >= 3)."""
    return [u for u in evaluated_units(result) if u.priority >= 3]


def excluded_units(result: RunResult) -> list[ProcessedUnit]:
    return [u for u in result.units if u.is_excluded]


def renewal_units(result: RunResult) -> list[ProcessedUnit]:
    """Equipos marcados para renovar (hardware OBSOLETO o acción RENOVAR)."""
    return [
        u
        for u in evaluated_units(result)
        if u.device_lifecycle_status == "OBSOLETO"
        or u.device_recommended_action == "RENOVAR"
    ]


def unknown_device_units(result: RunResult) -> list[ProcessedUnit]:
    """Unidades cuyo tipo de dispositivo no se pudo resolver (DESCONOCIDO)."""
    return [u for u in evaluated_units(result) if u.device_type_name == "DESCONOCIDO"]


def pending_validation_units(result: RunResult) -> list[ProcessedUnit]:
    """Equipos pendientes de validar/clasificar por DUMAX (POR_REVISAR)."""
    return [
        u
        for u in evaluated_units(result)
        if u.device_lifecycle_status == "POR_REVISAR"
        or u.device_recommended_action == "VALIDAR_MODELO"
    ]


def hardware_inventory(result: RunResult) -> list[dict]:
    """Inventario agregado por tipo de dispositivo (sin datos por unidad).

    Conectividad y vigencia se reportan en columnas separadas. La acción
    recomendada es la del tipo (idéntica para todas sus unidades).
    """
    groups: "OrderedDict[tuple, dict]" = OrderedDict()
    for u in evaluated_units(result):  # nunca incluye unidades excluidas
        key = (u.device_type_id, u.device_type_name)
        row = groups.get(key)
        if row is None:
            row = {
                "device_type_name": u.device_type_name,
                "device_type_id": u.device_type_id,
                "total": 0,
                "operando": 0,
                "con_incidencia": 0,
                "vigente": 0,
                "por_revisar": 0,
                "obsoleto": 0,
                "desconocido": 0,
                "recommended_action": u.device_recommended_action,
            }
            groups[key] = row
        row["total"] += 1
        if u.status == "OPERANDO":
            row["operando"] += 1
        elif u.priority > 0:
            row["con_incidencia"] += 1
        if u.device_lifecycle_status == "VIGENTE":
            row["vigente"] += 1
        elif u.device_lifecycle_status == "POR_REVISAR":
            row["por_revisar"] += 1
        elif u.device_lifecycle_status == "OBSOLETO":
            row["obsoleto"] += 1
        elif u.device_lifecycle_status == "DESCONOCIDO":
            row["desconocido"] += 1

    return sorted(groups.values(), key=lambda r: r["total"], reverse=True)
