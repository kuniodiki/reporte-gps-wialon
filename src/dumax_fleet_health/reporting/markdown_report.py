"""Reporte Markdown AGREGADO y seguro para publicar.

No incluye nombres de clientes/unidades, UIDs, ubicaciones ni datos de contacto.
Solo cifras agregadas y distribución por estado.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from ..logging_config import get_logger
from ..models import RunResult
from ._common import evaluated_units

logger = get_logger("reporting.markdown")

# Orden de estados para la distribución.
_STATUS_ORDER = [
    "OPERANDO",
    "PREVENTIVO",
    "ATENCION",
    "CRITICO",
    "FUERA_DE_SERVICIO",
    "SIN_HISTORIAL",
]


def _status_distribution(result: RunResult) -> Counter:
    return Counter(u.status for u in evaluated_units(result))


def _hardware_counts(result: RunResult) -> dict[str, int]:
    """Conteos agregados de vigencia del hardware (sin detalle por unidad)."""
    units = evaluated_units(result)
    lifecycle = Counter(u.device_lifecycle_status for u in units)
    return {
        "total": len(units),
        "VIGENTE": lifecycle.get("VIGENTE", 0),
        "POR_REVISAR": lifecycle.get("POR_REVISAR", 0),
        "OBSOLETO": lifecycle.get("OBSOLETO", 0),
        "DESCONOCIDO": lifecycle.get("DESCONOCIDO", 0),
        "desconocidos": sum(
            1 for u in units if u.device_type_name == "DESCONOCIDO"
        ),
    }


def generate_markdown(result: RunResult, output_path: Path) -> Path:
    """Genera el Markdown agregado. Funciona aun sin incidencias."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    dist = _status_distribution(result)

    lines: list[str] = []
    lines.append("# 📊 DUMAX Fleet Health Monitor")
    lines.append("")
    lines.append(f"**Fecha de actualización:** {result.generated_at_local}")
    lines.append(f"**Corte:** {result.snapshot_date}")
    lines.append("")
    lines.append("## Indicadores generales")
    lines.append("")
    lines.append("| Indicador | Valor |")
    lines.append("|---|---:|")
    lines.append(f"| Unidades evaluadas | {result.evaluated_units} |")
    lines.append(f"| Operando | {result.total_operando} |")
    lines.append(f"| Con incidencia | {result.total_incidents} |")
    lines.append(f"| Nivel de servicio | {result.overall_service_percent:.1f}% |")
    lines.append(f"| Objetivo de servicio | {result.service_target_percent:.0f}% |")
    lines.append(f"| Nuevas incidencias | {result.total_new_incidents} |")
    lines.append(f"| Recuperadas | {result.total_recovered} |")
    lines.append(f"| Casos críticos | {result.total_critical} |")
    lines.append(f"| Clientes bajo umbral | {result.clients_below_target} |")
    lines.append("")
    lines.append("## Distribución por estado")
    lines.append("")
    lines.append("| Estado | Unidades |")
    lines.append("|---|---:|")
    for status in _STATUS_ORDER:
        if dist.get(status):
            lines.append(f"| {status} | {dist[status]} |")
    lines.append("")

    # Vigencia del hardware: SOLO conteos agregados, nunca tipos por unidad,
    # nombres de unidad, UID ni IDs de hardware (el Markdown es publicable).
    hw = _hardware_counts(result)
    lines.append("## Vigencia del hardware")
    lines.append("")
    lines.append("| Indicador | Valor |")
    lines.append("|---|---:|")
    lines.append(f"| Equipos totales | {hw['total']} |")
    lines.append(f"| Equipos vigentes | {hw['VIGENTE']} |")
    lines.append(f"| Equipos por revisar | {hw['POR_REVISAR']} |")
    lines.append(f"| Equipos obsoletos | {hw['OBSOLETO']} |")
    lines.append(f"| Tipos de dispositivo desconocidos | {hw['desconocidos']} |")
    lines.append("")
    if result.errors:
        lines.append(f"> ⚠️ {len(result.errors)} unidad(es) no pudieron procesarse en esta corrida.")
        lines.append("")
    lines.append("_Reporte agregado. El detalle operativo se distribuye por canales privados._")
    lines.append("")

    output_path.write_text("\n".join(lines), encoding="utf-8")
    logger.info("Markdown generado: %s", output_path)
    return output_path
