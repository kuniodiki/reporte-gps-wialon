"""CSV de incidencias (unidades que requieren atención, sin duplicados).

Usa nombres de campo internos en inglés (formato de intercambio de datos). Solo
incluye unidades que requieren atención (no OPERANDO) y nunca coordenadas.
"""

from __future__ import annotations

import csv
from pathlib import Path

from ..logging_config import get_logger
from ..models import RunResult
from ._common import incident_units, sort_units_for_attention

logger = get_logger("reporting.csv")

# Campos internos (en inglés) exportados, en orden.
_FIELDS = [
    "client_id",
    "client_name",
    "account_name",
    "creator_id",
    "unit_id",
    "unit_name",
    "uid",
    "device_type_id",
    "device_type_name",
    "device_lifecycle_status",
    "device_recommended_action",
    "device_lifecycle_reason",
    "last_message_local",
    "offline_hours",
    "days_offline",
    "status",
    "priority",
    "is_new_incident",
    "is_recovered",
    "is_escalated",
    "is_recurrent",
    "consecutive_offline_days",
]


def generate_csv(result: RunResult, output_path: Path) -> Path:
    """Escribe el CSV de incidencias. Funciona aun sin incidencias (solo header)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    units = sort_units_for_attention(incident_units(result))

    seen: set[int] = set()
    written = 0
    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(_FIELDS)
        for unit in units:
            if unit.unit_id in seen:
                continue  # sin duplicados por unit_id
            seen.add(unit.unit_id)
            row = unit.to_dict()
            writer.writerow([row.get(field, "") for field in _FIELDS])
            written += 1

    logger.info("CSV de incidencias generado: %s (%d filas).", output_path, written)
    return output_path
