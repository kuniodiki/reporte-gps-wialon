"""Reporte Excel operativo con varias hojas y formato legible."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from ..logging_config import get_logger
from ..models import ClientSummary, ProcessedUnit, RunResult
from ._common import (
    critical_units,
    evaluated_units,
    excluded_units,
    hardware_inventory,
    new_incident_units,
    recovered_units,
    sort_units_for_attention,
)

logger = get_logger("reporting.excel")

# Columnas del detalle operativo (orden y encabezados en español; nombres internos
# en inglés en el modelo). Permiten identificar la unidad, su UID, el tipo de
# dispositivo y si el hardware requiere revisión/renovación.
_DETAIL_COLUMNS = [
    "Cliente",
    "Cuenta",
    "Nombre de unidad",
    "UID",
    "Tipo de dispositivo",
    "ID tipo de dispositivo",
    "Estado del hardware",
    "Acción recomendada",
    "Motivo de clasificación del hardware",
    "Última transmisión",
    "Horas offline",
    "Días offline",
    "Estado operativo",
    "Prioridad",
    "Nueva incidencia",
    "Recuperada",
    "Escalada",
    "Reincidente",
    "Días consecutivos offline",
    "Motivo de exclusión",
]

_SUMMARY_COLUMNS = [
    "ID Cliente",
    "Cuenta",
    "Nombre Cliente",
    "Total Flota",
    "Operando",
    "Preventivo",
    "Atención",
    "Crítico",
    "Fuera de Servicio",
    "Sin Historial",
    "% Servicio",
    "Nuevas Incidencias",
    "Recuperadas",
]

_INVENTORY_COLUMNS = [
    "Tipo de dispositivo",
    "ID tipo de dispositivo",
    "Cantidad total",
    "Operando",
    "Con incidencia",
    "Vigente",
    "Por revisar",
    "Obsoleto",
    "Desconocido",
    "Acción recomendada",
]


def _parse_local(local_str: Optional[str]) -> Optional[datetime]:
    """Convierte 'YYYY-MM-DD HH:MM' a datetime naive para que Excel lo trate como fecha."""
    if not local_str:
        return None
    try:
        return datetime.strptime(local_str, "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def _detail_row(unit: ProcessedUnit) -> dict[str, Any]:
    return {
        "Cliente": unit.client_name,
        "Cuenta": unit.account_name,
        "Nombre de unidad": unit.unit_name,
        "UID": unit.uid,
        "Tipo de dispositivo": unit.device_type_name,
        "ID tipo de dispositivo": unit.device_type_id,
        "Estado del hardware": unit.device_lifecycle_status,
        "Acción recomendada": unit.device_recommended_action,
        "Motivo de clasificación del hardware": unit.device_lifecycle_reason,
        "Última transmisión": _parse_local(unit.last_message_local),
        "Horas offline": unit.offline_hours,
        "Días offline": unit.days_offline,
        "Estado operativo": unit.status,
        "Prioridad": unit.priority,
        "Nueva incidencia": "Sí" if unit.is_new_incident else "",
        "Recuperada": "Sí" if unit.is_recovered else "",
        "Escalada": "Sí" if unit.is_escalated else "",
        "Reincidente": "Sí" if unit.is_recurrent else "",
        "Días consecutivos offline": unit.consecutive_offline_days,
        "Motivo de exclusión": unit.exclusion_reason or "",
    }


def _dedupe_by_unit_id(units: list[ProcessedUnit]) -> list[ProcessedUnit]:
    """Elimina duplicados por unit_id conservando el primero."""
    seen: set[int] = set()
    unique: list[ProcessedUnit] = []
    for u in units:
        if u.unit_id in seen:
            continue
        seen.add(u.unit_id)
        unique.append(u)
    return unique


def _detail_df(units: list[ProcessedUnit]) -> pd.DataFrame:
    units = sort_units_for_attention(_dedupe_by_unit_id(units))
    rows = [_detail_row(u) for u in units]
    return pd.DataFrame(rows, columns=_DETAIL_COLUMNS)


def _summary_df(summaries: list[ClientSummary]) -> pd.DataFrame:
    rows = []
    for s in summaries:
        rows.append(
            {
                "ID Cliente": s.client_id,
                "Cuenta": s.account_name,
                "Nombre Cliente": s.client_name,
                "Total Flota": s.total_units,
                "Operando": s.operando,
                "Preventivo": s.preventivo,
                "Atención": s.atencion,
                "Crítico": s.critico,
                "Fuera de Servicio": s.fuera_de_servicio,
                "Sin Historial": s.sin_historial,
                # Fracción para formato de porcentaje real en Excel.
                "% Servicio": round(s.service_percent / 100, 4),
                "Nuevas Incidencias": s.nuevas_incidencias,
                "Recuperadas": s.recuperadas,
            }
        )
    return pd.DataFrame(rows, columns=_SUMMARY_COLUMNS)


def _inventory_df(result: RunResult) -> pd.DataFrame:
    rows = [
        {
            "Tipo de dispositivo": r["device_type_name"],
            "ID tipo de dispositivo": r["device_type_id"],
            "Cantidad total": r["total"],
            "Operando": r["operando"],
            "Con incidencia": r["con_incidencia"],
            "Vigente": r["vigente"],
            "Por revisar": r["por_revisar"],
            "Obsoleto": r["obsoleto"],
            "Desconocido": r["desconocido"],
            "Acción recomendada": r["recommended_action"],
        }
        for r in hardware_inventory(result)
    ]
    return pd.DataFrame(rows, columns=_INVENTORY_COLUMNS)


def _style_sheet(
    ws: Worksheet,
    df: pd.DataFrame,
    *,
    number_formats: Optional[dict[str, str]] = None,
) -> None:
    """Aplica congelado de encabezado, autofiltro, anchos y formatos numéricos."""
    n_rows = len(df) + 1  # +1 encabezado
    n_cols = len(df.columns)
    if n_cols == 0:
        return

    last_col = get_column_letter(n_cols)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{last_col}{n_rows}"

    number_formats = number_formats or {}
    for idx, col_name in enumerate(df.columns, start=1):
        letter = get_column_letter(idx)
        # Ancho según el contenido (acotado para evitar columnas enormes).
        # Se convierte cada valor a texto ANTES de medir su longitud. No se usa
        # ``astype(str).map(len)`` porque pandas 3.0 conserva los NaN/None como
        # float (no como "nan"), y ``len(float)`` lanza TypeError. ``len(str(v))``
        # es robusto en pandas 2.x y 3.x (NaN -> "nan").
        max_len = len(str(col_name))
        if not df.empty:
            col_max = df[col_name].map(lambda value: len(str(value))).max()
            max_len = max(max_len, int(col_max))
        ws.column_dimensions[letter].width = min(max(max_len + 2, 10), 45)

        fmt = number_formats.get(col_name)
        if fmt:
            for row in range(2, n_rows + 1):
                ws.cell(row=row, column=idx).number_format = fmt


def generate_excel(result: RunResult, output_path: Path) -> Path:
    """Genera el Excel con todas las hojas. Funciona con DataFrames vacíos."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    df_summary = _summary_df(result.client_summaries)
    df_new = _detail_df(new_incident_units(result))
    df_critical = _detail_df(critical_units(result))
    df_recovered = _detail_df(recovered_units(result))
    df_detail = _detail_df(evaluated_units(result))
    df_excluded = _detail_df(excluded_units(result))
    df_inventory = _inventory_df(result)

    detail_formats = {
        "Horas offline": "0.0",
        "Última transmisión": "yyyy-mm-dd hh:mm",
    }

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        sheets: list[tuple[str, pd.DataFrame, dict[str, str]]] = [
            ("Resumen General", df_summary, {"% Servicio": "0.0%"}),
            ("Nuevas Incidencias", df_new, detail_formats),
            ("Casos Criticos", df_critical, detail_formats),
            ("Recuperadas", df_recovered, detail_formats),
            ("Detalle Completo", df_detail, detail_formats),
            ("Inventario Hardware", df_inventory, {}),
            ("Exclusiones", df_excluded, detail_formats),
        ]
        for name, df, fmts in sheets:
            df.to_excel(writer, sheet_name=name, index=False)
            _style_sheet(writer.sheets[name], df, number_formats=fmts)

    logger.info("Excel generado: %s", output_path)
    return output_path
