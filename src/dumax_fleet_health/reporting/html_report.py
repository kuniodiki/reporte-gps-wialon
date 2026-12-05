"""Reporte HTML renderizado con Jinja2 (autoescape activado).

Todo el contenido dinámico se escapa automáticamente: los nombres de unidad o
cliente no pueden inyectar HTML.
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..logging_config import get_logger
from ..models import RunResult
from ._common import (
    critical_units,
    evaluated_units,
    incident_units,
    new_incident_units,
    pending_validation_units,
    recovered_units,
    renewal_units,
    sort_units_for_attention,
    unknown_device_units,
)

# Máximo de filas que se incluyen en el cuerpo del correo (el resto va en el Excel).
_EMAIL_MAX_ROWS = 25

logger = get_logger("reporting.html")

# templates/ está en la raíz del repo (src/dumax_fleet_health/reporting/ -> parents[3]).
_TEMPLATES_DIR = Path(__file__).resolve().parents[3] / "templates"


def _environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _build_context(result: RunResult) -> dict:
    clients_below = [
        s
        for s in result.client_summaries
        if s.evaluated_units > 0 and s.service_percent < result.service_target_percent
    ]
    return {
        "result": result,
        "service_percent": result.overall_service_percent,
        "target": result.service_target_percent,
        "summaries": result.client_summaries,
        "clients_below": clients_below,
        "new_incidents": sort_units_for_attention(new_incident_units(result)),
        "recovered": recovered_units(result),
        "critical": sort_units_for_attention(critical_units(result)),
        "renewal": sort_units_for_attention(renewal_units(result)),
        "unknown_devices": sort_units_for_attention(unknown_device_units(result)),
        "pending_validation": sort_units_for_attention(pending_validation_units(result)),
        "detail": sort_units_for_attention(incident_units(result)),
    }


def generate_html(result: RunResult, output_path: Path) -> Path:
    """Renderiza el HTML y lo escribe. Se abre localmente sin servidor."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    env = _environment()
    template = env.get_template("report.html")
    html = template.render(**_build_context(result))
    output_path.write_text(html, encoding="utf-8")
    logger.info("HTML generado: %s", output_path)
    return output_path


def render_email_html(result: RunResult, github_run_url: str | None) -> str:
    """Renderiza el cuerpo HTML del correo interno.

    El cuerpo incluye una tabla LIMITADA (máx. ``_EMAIL_MAX_ROWS`` casos
    prioritarios); el resto se anuncia como "casos adicionales" y queda en el
    Excel adjunto (solo cuando el envío real esté habilitado).
    """
    env = _environment()
    template = env.get_template("email.html")
    context = _build_context(result)

    prioritized = sort_units_for_attention(incident_units(result))
    context["email_units"] = prioritized[:_EMAIL_MAX_ROWS]
    context["email_extra_count"] = max(0, len(prioritized) - _EMAIL_MAX_ROWS)
    context["github_run_url"] = github_run_url
    return template.render(**context)
