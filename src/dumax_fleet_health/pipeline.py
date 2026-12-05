"""Orquestación del pipeline completo (reutilizable y testeable).

Wialon -> extracción -> normalización -> clasificación -> historial ->
comparación -> reportes -> notificación.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Any

from . import mock_data
from .ci_state import ci_state_path, load_ci_state, save_ci_state
from .classification import process_units
from .comparisons import apply_comparisons, assemble_run_result
from .config import AppConfig, load_device_lifecycle, load_exclusions, load_rules
from .history import load_previous_state, save_snapshot
from .logging_config import get_logger
from .models import RunResult
from .normalization import (
    build_device_type_map,
    build_resource_map,
    get_zoneinfo,
    to_raw_units,
)
from .notifications.email_notifier import send_notification
from .reporting.csv_report import generate_csv
from .reporting.excel_report import generate_excel
from .reporting.html_report import generate_html, render_email_html
from .reporting.markdown_report import generate_markdown
from .wialon_client import WialonClient

logger = get_logger("pipeline")


def _fetch_raw_items(config: AppConfig, now_ts: int) -> tuple[list, list, list]:
    """Obtiene (recursos, unidades, tipos_hw) de Wialon o del mock.

    Recursos y catálogo de tipos de dispositivo se consultan UNA sola vez cada uno
    (no por unidad). El cliente/cuenta se resuelve con ``bact`` contra ``avl_resource``.
    """
    if config.mock:
        logger.warning("MODO MOCK: usando datos de ejemplo, sin conexión a Wialon.")
        return (
            mock_data.resources(),
            mock_data.units(now_ts),
            mock_data.hw_types(),
        )

    assert config.wialon_token  # garantizado por load_config cuando no es mock
    with WialonClient(config.wialon_token, config.wialon_host) as client:
        resources = client.search_resources()  # una sola llamada
        hw_types = client.get_hw_types()  # una sola llamada por ejecución
        units = client.search_units()
    return resources, units, hw_types


def run_pipeline(config: AppConfig, *, data_dir: Path, reports_dir: Path) -> RunResult:
    """Ejecuta el pipeline completo y devuelve el ``RunResult``.

    Lanza excepciones ante fallos críticos (config inválida, fallo total de
    Wialon). Los errores por unidad se acumulan en ``result.errors``.
    """
    rules = load_rules(config.rules_path)
    exclusions = load_exclusions(config.exclusions_path)
    device_lifecycle = load_device_lifecycle(config.device_lifecycle_path)

    tz = get_zoneinfo(config.timezone)
    now_ts = int(time.time())
    now_local = datetime.fromtimestamp(now_ts, tz=tz)
    snapshot_date = now_local.strftime("%Y-%m-%d")
    generated_at_local = now_local.strftime("%Y-%m-%d %H:%M") + f" ({config.timezone})"

    # 1-3. Extracción + normalización.
    resources, units, hw_types = _fetch_raw_items(config, now_ts)
    resource_map = build_resource_map(resources)
    device_types_by_id = build_device_type_map(hw_types)
    raw_units, errors = to_raw_units(units, resource_map, device_types_by_id)

    unknown_types = sum(1 for r in raw_units if r.device_type_name == "DESCONOCIDO")
    unresolved_clients = sum(
        1 for r in raw_units if r.client_name == "CLIENTE_NO_RESUELTO"
    )
    logger.info(
        "Recursos=%d, catálogo tipos=%d, tipo DESCONOCIDO=%d, cliente no resuelto=%d.",
        len(resource_map),
        len(device_types_by_id),
        unknown_types,
        unresolved_clients,
    )

    # 4-5. Clasificación (operativa + vigencia de hardware, dimensiones separadas).
    processed = process_units(
        raw_units,
        rules,
        exclusions,
        now_ts=now_ts,
        tz=tz,
        snapshot_date=snapshot_date,
        device_lifecycle=device_lifecycle,
    )

    # 6-7. Historial + comparación.
    # Local: snapshots CSV detallados. En CI (checkout limpio) esos no persisten,
    # así que si no hay snapshot local se usa el estado sanitizado restaurado por
    # el workflow (data/ci_state/current_state.json).
    previous_state = load_previous_state(data_dir, snapshot_date)
    state_source = "snapshot local"
    if not previous_state:
        previous_state = load_ci_state(
            ci_state_path(data_dir), current_date=snapshot_date
        )
        state_source = "estado CI sanitizado" if previous_state else "ninguno (1ª ejecución)"
    logger.info("Estado anterior tomado de: %s.", state_source)
    missing_ids = apply_comparisons(processed, previous_state, rules)

    result = assemble_run_result(
        units=processed,
        errors=errors,
        missing_ids=missing_ids,
        snapshot_date=snapshot_date,
        generated_at_local=generated_at_local,
        rules=rules,
    )

    partner_excluded = sum(
        1
        for u in processed
        if u.is_excluded and u.exclusion_reason and "Partner" in u.exclusion_reason
    )
    logger.info(
        "Conciliación: recibido=%d, operativo=%d, excluido=%d (partner=%d), errores=%d.",
        result.total_units,
        result.evaluated_units,
        result.total_excluded,
        partner_excluded,
        len(result.errors),
    )

    # Persistir snapshot del día (después de comparar contra el anterior).
    save_snapshot(processed, data_dir, snapshot_date)

    # 8. Reportes.
    latest = reports_dir / "latest"
    excel_path = generate_excel(result, latest / "REPORTE_LOGISTICA.xlsx")
    generate_html(result, latest / "REPORTE_LOGISTICA.html")
    generate_markdown(result, latest / "REPORTE_LOGISTICA.md")
    generate_csv(result, latest / "incidencias.csv")

    # Publicar el estado sanitizado SOLO tras generar los reportes correctamente
    # (si algo anterior falla, no se escribe y el workflow no lo sube).
    # Solo unidades OPERATIVAS (no excluidas): las partner (p. ej. Partner Ejemplo)
    # quedan fuera del historial para que jamás influyan en comparaciones futuras
    # (incluida la detección de "ausentes"). La conciliación general sigue contando
    # recibidas = incluidas + excluidas + errores.
    ci_units = [unit for unit in processed if not unit.is_excluded]
    save_ci_state(ci_units, ci_state_path(data_dir), snapshot_date)

    # 9. Notificación (dry-run por defecto).
    email_html = render_email_html(result, config.github_run_url)
    email_result = send_notification(
        result, config.email, html_body=email_html, excel_path=excel_path
    )
    logger.info(
        "Correo: attempted=%s sent=%s (%s)",
        email_result.attempted,
        email_result.sent,
        email_result.reason,
    )

    _log_error_summary(result)
    return result


def _log_error_summary(result: RunResult) -> None:
    """Imprime un resumen final de errores parciales."""
    if not result.errors:
        logger.info("Sin errores parciales de procesamiento.")
        return
    logger.warning("=== RESUMEN DE ERRORES PARCIALES (%d) ===", len(result.errors))
    for err in result.errors:
        logger.warning("  unidad %s (%s): %s", err.unit_id, err.unit_name, err.error)


def write_github_summary(result: RunResult, summary_path: str | None) -> None:
    """Escribe un resumen en GITHUB_STEP_SUMMARY si la variable está definida."""
    if not summary_path:
        return
    lines = [
        "## DUMAX Fleet Health Monitor",
        "",
        f"- **Corte:** {result.snapshot_date}",
        f"- **Unidades evaluadas:** {result.evaluated_units}",
        f"- **Nivel de servicio:** {result.overall_service_percent:.1f}%",
        f"- **Nuevas incidencias:** {result.total_new_incidents}",
        f"- **Recuperadas:** {result.total_recovered}",
        f"- **Casos críticos:** {result.total_critical}",
        f"- **Clientes bajo umbral:** {result.clients_below_target}",
        f"- **Unidades ausentes:** {len(result.missing_unit_ids)}",
        f"- **Errores parciales:** {len(result.errors)}",
    ]
    with open(summary_path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
