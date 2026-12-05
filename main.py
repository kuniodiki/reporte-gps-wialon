"""Punto de entrada de DUMAX Fleet Health Monitor.

Uso:
    python main.py            # corrida normal (requiere WIALON_TOKEN)
    MOCK=true python main.py  # corrida con datos de ejemplo, sin token

Códigos de salida:
    0  ejecución correcta (puede haber errores parciales por unidad)
    1  error crítico (configuración inválida o fallo total de Wialon)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Permitir `python main.py` sin instalación previa, añadiendo src/ al path.
PROJECT_ROOT = Path(__file__).resolve().parent
SRC = PROJECT_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from dumax_fleet_health.config import ConfigError, load_config  # noqa: E402
from dumax_fleet_health.logging_config import configure_logging, get_logger  # noqa: E402
from dumax_fleet_health.pipeline import run_pipeline, write_github_summary  # noqa: E402
from dumax_fleet_health.wialon_client import WialonError  # noqa: E402


def main() -> int:
    """Ejecuta el pipeline y devuelve el código de salida."""
    try:
        config = load_config()
    except ConfigError as exc:
        # Sin logging configurado aún: mensaje directo a stderr.
        print(f"[ERROR DE CONFIGURACIÓN] {exc}", file=sys.stderr)
        return 1

    # Redactar el token real de cualquier log, como defensa en profundidad.
    secrets = [s for s in (config.wialon_token, config.email.smtp_password) if s]
    configure_logging(level=config.log_level, secrets=secrets)
    logger = get_logger("main")

    data_dir = PROJECT_ROOT / "data"
    reports_dir = PROJECT_ROOT / "reports"

    try:
        result = run_pipeline(config, data_dir=data_dir, reports_dir=reports_dir)
    except (ConfigError, WialonError) as exc:
        logger.error("Error crítico, abortando: %s", exc)
        return 1
    except Exception:  # noqa: BLE001 - última red de seguridad, con traza completa
        logger.exception("Error inesperado durante la ejecución.")
        return 1

    write_github_summary(result, os.environ.get("GITHUB_STEP_SUMMARY"))
    logger.info(
        "Ejecución completada: %d evaluadas, %.1f%% servicio.",
        result.evaluated_units,
        result.overall_service_percent,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
