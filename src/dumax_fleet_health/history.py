"""Persistencia de historial diario y carga del estado anterior.

Cada ejecución guarda un snapshot ``data/snapshots/YYYY-MM-DD.csv`` y actualiza
``data/current_state.csv``. La comparación usa el último snapshot ESTRICTAMENTE
anterior a la fecha actual, para no compararse contra sí misma al re-ejecutar.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from .logging_config import get_logger
from .models import ProcessedUnit

logger = get_logger("history")

# Columnas persistidas (subconjunto estable y suficiente para comparación).
SNAPSHOT_FIELDS = [
    "unit_id",
    "unit_name",
    "uid",
    "client_id",
    "client_name",
    "account_name",
    "creator_id",
    "device_type_id",
    "device_type_name",
    "last_message_utc",
    "offline_hours",
    "days_offline",
    "status",
    "priority",
    "is_excluded",
    "snapshot_date",
    "consecutive_offline_days",
    "is_recovered",
]


@dataclass(frozen=True)
class PreviousState:
    """Estado mínimo de una unidad en el snapshot anterior."""

    status: str
    priority: int
    consecutive_offline_days: int
    is_recovered: bool


def _snapshot_dir(base_dir: Path) -> Path:
    return base_dir / "snapshots"


def save_snapshot(
    units: list[ProcessedUnit], base_dir: Path, snapshot_date: str
) -> Path:
    """Escribe el snapshot del día y actualiza ``current_state.csv``.

    Returns:
        Ruta del archivo de snapshot escrito.
    """
    snap_dir = _snapshot_dir(base_dir)
    snap_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = snap_dir / f"{snapshot_date}.csv"

    _write_csv(snapshot_path, units)
    _write_csv(base_dir / "current_state.csv", units)
    logger.info("Snapshot guardado: %s (%d unidades).", snapshot_path, len(units))
    return snapshot_path


def _write_csv(path: Path, units: list[ProcessedUnit]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SNAPSHOT_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for unit in units:
            row = unit.to_dict()
            writer.writerow({key: row.get(key, "") for key in SNAPSHOT_FIELDS})


def find_previous_snapshot(base_dir: Path, current_date: str) -> Optional[Path]:
    """Encuentra el snapshot dado con fecha estrictamente menor a la actual."""
    snap_dir = _snapshot_dir(base_dir)
    if not snap_dir.exists():
        return None
    try:
        current = date.fromisoformat(current_date)
    except ValueError:
        current = None

    candidates: list[tuple[str, Path]] = []
    for path in snap_dir.glob("*.csv"):
        stem = path.stem
        try:
            d = date.fromisoformat(stem)
        except ValueError:
            continue
        if current is None or d < current:
            candidates.append((stem, path))

    if not candidates:
        return None
    candidates.sort(key=lambda t: t[0])
    return candidates[-1][1]


def load_previous_state(base_dir: Path, current_date: str) -> dict[int, PreviousState]:
    """Carga el estado anterior por ``unit_id`` desde el snapshot previo.

    Devuelve un dict vacío si no hay snapshot anterior (primera corrida).
    """
    path = find_previous_snapshot(base_dir, current_date)
    if path is None:
        logger.info("No hay snapshot anterior; primera corrida o historial vacío.")
        return {}

    state: dict[int, PreviousState] = {}
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            try:
                unit_id = int(row["unit_id"])
            except (KeyError, ValueError):
                continue
            state[unit_id] = PreviousState(
                status=row.get("status", ""),
                priority=_safe_int(row.get("priority"), 0),
                consecutive_offline_days=_safe_int(row.get("consecutive_offline_days"), 0),
                is_recovered=str(row.get("is_recovered", "")).strip().lower() in {"true", "1"},
            )
    logger.info("Estado anterior cargado de %s (%d unidades).", path.name, len(state))
    return state


def _safe_int(value: Optional[str], default: int) -> int:
    try:
        return int(float(value)) if value not in (None, "") else default
    except (ValueError, TypeError):
        return default
