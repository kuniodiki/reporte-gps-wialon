"""Estado sanitizado del historial para persistir entre ejecuciones de CI.

A diferencia de los snapshots locales DETALLADOS (``history.py``: CSV con cliente,
unidad, UID, tipo de dispositivo, etc.), este estado contiene SOLO los campos
mínimos para comparar unidades entre ejecuciones:

    unit_id, status, priority, consecutive_offline_days, is_recovered

Esos campos bastan para detectar: nueva incidencia, recuperación, escalamiento,
reincidencia, días consecutivos offline y unidad ausente. NUNCA se incluyen
nombres, UID, tipo de dispositivo, cuentas, correos, teléfonos, coordenadas,
posición, token ni sid.

Se usa en GitHub Actions: el runner parte de un checkout limpio, por lo que los
snapshots locales no persisten; el workflow restaura este JSON (artifact
``dumax-history``) antes de ejecutar y lo vuelve a publicar tras una corrida
exitosa.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .history import PreviousState
from .logging_config import get_logger
from .models import ProcessedUnit

logger = get_logger("ci_state")

#: Versión del esquema del estado sanitizado. Subir si cambian los campos.
SCHEMA_VERSION = 1
#: Versiones que esta implementación sabe leer.
SUPPORTED_SCHEMA_VERSIONS = frozenset({1})

#: Claves permitidas por unidad (lista blanca; nada sensible).
_UNIT_KEYS = ("unit_id", "status", "priority", "consecutive_offline_days", "is_recovered")
#: Claves permitidas en el nivel superior del documento.
_TOP_KEYS = frozenset({"schema_version", "snapshot_date", "generated_at_utc", "units"})

# --- ÚNICA fuente de verdad de la ruta -------------------------------------- #
CI_STATE_DIRNAME = "ci_state"
CI_STATE_FILENAME = "current_state.json"
#: Ruta relativa canónica. EL WORKFLOW DEBE USAR EXACTAMENTE ESTA CADENA.
CI_STATE_RELPATH = f"data/{CI_STATE_DIRNAME}/{CI_STATE_FILENAME}"


def ci_state_path(data_dir: Path) -> Path:
    """Ruta del estado sanitizado de CI (separada de los snapshots locales).

    Deriva de las mismas constantes que ``CI_STATE_RELPATH`` para que el código
    Python y el workflow escriban/lean exactamente el mismo archivo.
    """
    return data_dir / CI_STATE_DIRNAME / CI_STATE_FILENAME


def build_ci_state(units: list[ProcessedUnit], snapshot_date: str) -> dict[str, Any]:
    """Construye el dict del estado sanitizado (sin datos identificables)."""
    return {
        "schema_version": SCHEMA_VERSION,
        "snapshot_date": snapshot_date,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "units": [
            {
                "unit_id": u.unit_id,
                "status": u.status,
                "priority": u.priority,
                "consecutive_offline_days": u.consecutive_offline_days,
                "is_recovered": bool(u.is_recovered),
            }
            for u in units
        ],
    }


def save_ci_state(units: list[ProcessedUnit], path: Path, snapshot_date: str) -> Path:
    """Escribe el estado sanitizado en ``path`` de forma ATÓMICA (JSON UTF-8).

    Crea explícitamente el directorio padre y escribe en un archivo temporal del
    mismo directorio que luego se renombra (``os.replace``), de modo que nunca
    queda un JSON parcial si el proceso se interrumpe a mitad.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    state = build_ci_state(units, snapshot_date)
    payload = json.dumps(state, ensure_ascii=False, indent=2)

    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=".current_state.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)  # renombrado atómico
    except BaseException:
        # No dejar temporales ni JSON parcial si algo falla.
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    logger.info(
        "Estado CI sanitizado guardado: %s (esquema v%d, %d unidades).",
        path,
        SCHEMA_VERSION,
        len(state["units"]),
    )
    return path


def validate_state(data: Any) -> Optional[str]:
    """Valida la estructura. Devuelve ``None`` si es válida, o el motivo si no."""
    if not isinstance(data, dict):
        return "la raíz no es un objeto JSON"
    version = data.get("schema_version")
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        return f"schema_version no soportada: {version!r}"
    extra_top = set(data.keys()) - _TOP_KEYS
    if extra_top:
        return f"claves de nivel superior no permitidas: {sorted(extra_top)}"
    units = data.get("units")
    if not isinstance(units, list):
        return "'units' no es una lista"
    allowed = set(_UNIT_KEYS)
    for item in units:
        if not isinstance(item, dict):
            return "una unidad no es un objeto"
        keys = set(item.keys())
        if not {"unit_id", "status", "priority"} <= keys:
            return "una unidad carece de campos mínimos (unit_id/status/priority)"
        not_allowed = keys - allowed
        if not_allowed:
            # Defensa de privacidad: ningún campo fuera de la lista blanca.
            return f"una unidad tiene campos no permitidos: {sorted(not_allowed)}"
    return None


def load_ci_state(
    path: Path, *, current_date: Optional[str] = None
) -> dict[int, PreviousState]:
    """Carga el estado sanitizado como ``{unit_id: PreviousState}``.

    Devuelve ``{}`` (registrando el motivo) y se trata como PRIMERA ejecución si:
    no existe, el JSON es inválido/corrupto, la versión no es soportada, la
    estructura es inválida, o su ``snapshot_date`` no es estrictamente anterior a
    ``current_date`` (para no compararse contra sí mismo en una reejecución).
    Nunca registra contenido sensible (no lo hay) ni lanza excepción.
    """
    if not path.exists():
        logger.info("Sin historial CI previo (%s); primera ejecución.", path.name)
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, ValueError) as exc:
        logger.warning(
            "Historial CI ilegible/corrupto (%s); se ignora y se parte de cero.",
            type(exc).__name__,
        )
        return {}

    reason = validate_state(data)
    if reason:
        logger.warning("Historial CI inválido (%s); se ignora y se parte de cero.", reason)
        return {}

    if current_date is not None:
        snap_date = str(data.get("snapshot_date", ""))
        # Fechas ISO 'YYYY-MM-DD' comparan correctamente como texto.
        if snap_date >= current_date:
            logger.info(
                "Historial CI (%s) no es anterior al corte %s; primera ejecución.",
                snap_date,
                current_date,
            )
            return {}

    state: dict[int, PreviousState] = {}
    for item in data["units"]:
        try:
            unit_id = int(item["unit_id"])
        except (KeyError, TypeError, ValueError):
            continue
        state[unit_id] = PreviousState(
            status=str(item.get("status", "")),
            priority=int(item.get("priority", 0) or 0),
            consecutive_offline_days=int(item.get("consecutive_offline_days", 0) or 0),
            is_recovered=bool(item.get("is_recovered", False)),
        )
    logger.info("Historial CI cargado: %d unidades.", len(state))
    return state


def _cli(argv: Optional[list[str]] = None) -> int:
    """CLI mínima para validar un archivo de estado en el workflow.

    Uso: ``python -m dumax_fleet_health.ci_state validate <ruta>``
    Códigos: 0 = válido; 1 = ausente/corrupto/no soportado; 2 = uso incorrecto.
    """
    import sys

    args = argv if argv is not None else sys.argv[1:]
    if len(args) == 2 and args[0] == "validate":
        path = Path(args[1])
        if not path.exists():
            print("NO_EXISTE")
            return 1
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, ValueError):
            print("JSON_INVALIDO")
            return 1
        reason = validate_state(data)
        if reason:
            print(f"INVALIDO: {reason}")
            return 1
        # No imprime unidades ni contenido sensible: solo el conteo.
        print("Estado CI válido")
        print(f"Cantidad de unidades: {len(data.get('units', []))}")
        return 0
    print("uso: python -m dumax_fleet_health.ci_state validate <ruta>")
    return 2


if __name__ == "__main__":
    import sys

    sys.exit(_cli())
