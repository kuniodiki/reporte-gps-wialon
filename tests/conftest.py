"""Fixtures y utilidades compartidas por las pruebas."""

from __future__ import annotations

import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

# Asegurar que src/ esté en el path al correr pytest desde la raíz.
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from dumax_fleet_health.classification import process_units  # noqa: E402
from dumax_fleet_health.comparisons import apply_comparisons, assemble_run_result  # noqa: E402
from dumax_fleet_health.config import (  # noqa: E402
    ClassificationRules,
    DeviceLifecyclePolicy,
    Exclusions,
    load_device_lifecycle,
    load_rules,
)
from dumax_fleet_health.history import PreviousState  # noqa: E402
from dumax_fleet_health.models import RawUnit, RunResult  # noqa: E402

# 2024-01-15 12:00:00 UTC -> ancla de tiempo determinista para las pruebas.
NOW_TS = 1_705_320_000
HOUR = 3600
TZ = ZoneInfo("America/Mexico_City")


@pytest.fixture(autouse=True)
def _no_real_dotenv(monkeypatch):
    """Aísla las pruebas del ``.env`` real del desarrollador.

    ``load_config`` invoca ``load_dotenv`` sobre el ``.env`` del proyecto; si el
    desarrollador tiene un token real ahí, contaminaría las pruebas de config (y
    podría filtrarlo a la salida). Lo neutralizamos en todas las pruebas: la
    configuración solo proviene de variables de entorno explícitas del test.
    """
    import dumax_fleet_health.config as cfg

    monkeypatch.setattr(cfg, "load_dotenv", lambda *args, **kwargs: False)


@pytest.fixture
def rules() -> ClassificationRules:
    """Reglas reales cargadas desde el YAML de ejemplo."""
    return load_rules("config/reglas.yml")  # cae al *.example.yml


@pytest.fixture
def empty_exclusions() -> Exclusions:
    return Exclusions()


@pytest.fixture
def lifecycle() -> DeviceLifecyclePolicy:
    """Política de vigencia cargada desde el YAML de ejemplo."""
    return load_device_lifecycle("config/device_lifecycle.yml")  # cae al *.example.yml


def make_raw_unit(
    unit_id: int,
    *,
    client_id: int = 1001,
    hours_ago: float | None = 1.0,
    uid: str = "UID-DEFAULT",
    unit_name: str = "UNIT",
    client_name: str = "Cliente Demo",
    creator_id: int | None = 8001,
    device_type_id: int | None = 1,
    device_type_name: str = "Ruptela Eco5",
) -> RawUnit:
    """Construye un ``RawUnit`` con la última transmisión a N horas del ancla."""
    last_ts = None if hours_ago is None else int(NOW_TS - hours_ago * HOUR)
    return RawUnit(
        unit_id=unit_id,
        unit_name=unit_name,
        uid=uid,
        client_id=client_id,
        client_name=client_name,
        account_name="Cuenta Demo",
        creator_id=creator_id,
        last_message_ts=last_ts,
        device_type_id=device_type_id,
        device_type_name=device_type_name,
    )


def build_result(
    raw_units: list[RawUnit],
    rules: ClassificationRules,
    *,
    exclusions: Exclusions | None = None,
    previous_state: dict[int, PreviousState] | None = None,
    device_lifecycle: DeviceLifecyclePolicy | None = None,
) -> RunResult:
    """Corre el sub-pipeline (clasificación + comparación + agregación)."""
    processed = process_units(
        raw_units,
        rules,
        exclusions or Exclusions(),
        now_ts=NOW_TS,
        tz=TZ,
        snapshot_date="2024-01-15",
        device_lifecycle=device_lifecycle,
    )
    missing = apply_comparisons(processed, previous_state or {}, rules)
    return assemble_run_result(
        units=processed,
        errors=[],
        missing_ids=missing,
        snapshot_date="2024-01-15",
        generated_at_local="2024-01-15 06:00 (America/Mexico_City)",
        rules=rules,
    )
