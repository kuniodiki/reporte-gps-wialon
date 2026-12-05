"""Pruebas de pipeline, flags de Wialon, catálogo único y privacidad.

No se hace ninguna llamada de red real: se inyecta un cliente falso o se usa el
modo mock.
"""

from __future__ import annotations

import logging

from dumax_fleet_health import mock_data, pipeline
from dumax_fleet_health.config import load_config
from dumax_fleet_health.logging_config import _RedactingFilter
from dumax_fleet_health.normalization import build_resource_map, to_raw_units
from dumax_fleet_health.wialon_client import _FLAGS_UNIT, WialonClient

LAT = "19.4326"
LON = "-99.1332"


class _CountingClient:
    """Cliente Wialon falso que cuenta llamadas (sin red)."""

    def __init__(self, *args, **kwargs):
        self.calls = {"resources": 0, "units": 0, "hw": 0}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def search_resources(self):
        self.calls["resources"] += 1
        return mock_data.resources()

    def search_units(self):
        self.calls["units"] += 1
        return mock_data.units(1_705_320_000)

    def get_hw_types(self):
        self.calls["hw"] += 1
        return mock_data.hw_types()


# --- Flags de Wialon (contrato validado vs. cuenta real) ------------------ #
def test_unit_flags_equal_1285():
    """Contrato validado: _FLAGS_UNIT == 1285 (1 | 4 | 256 | 1024).

    El bit billing (4) es imprescindible: con 1281 el payload real no trae crt/bact.
    """
    assert _FLAGS_UNIT == 1285
    assert _FLAGS_UNIT == 1 | 4 | 256 | 1024
    assert _FLAGS_UNIT & 1 and _FLAGS_UNIT & 4 and _FLAGS_UNIT & 256 and _FLAGS_UNIT & 1024


def test_normalization_keeps_uid_hw_lastmessage():
    """uid, hw (tipo) y lmsg.t se normalizan correctamente tras los flags."""
    units = mock_data.units(1_705_320_000)
    rmap = build_resource_map(mock_data.resources())
    raw, errors = to_raw_units(units, rmap, {1: "Ruptela Eco5"})
    assert not errors
    sample = next(r for r in raw if r.unit_id == 9001)
    assert sample.uid == "111000111"  # uid normalizado
    assert sample.device_type_name == "Ruptela Eco5"  # hw normalizado vía catálogo
    assert sample.last_message_ts is not None  # lmsg.t normalizado


# --- Catálogo y recursos únicos / sin llamada por unidad ------------------ #
def test_resources_and_catalog_fetched_once(monkeypatch, tmp_path):
    """Recursos y catálogo de tipos se piden una sola vez; unidades, una vez."""
    created = {}

    def factory(*args, **kwargs):
        client = _CountingClient()
        created["client"] = client
        return client

    monkeypatch.setattr(pipeline, "WialonClient", factory)
    monkeypatch.setenv("MOCK", "false")
    monkeypatch.setenv("WIALON_TOKEN", "x-token")
    monkeypatch.setenv("EMAIL_DRY_RUN", "true")
    config = load_config()

    pipeline.run_pipeline(config, data_dir=tmp_path / "data", reports_dir=tmp_path / "rep")

    calls = created["client"].calls
    assert calls["resources"] == 1, "los recursos deben pedirse una sola vez"
    assert calls["hw"] == 1, "el catálogo de tipos debe pedirse una sola vez"
    assert calls["units"] == 1, "no debe haber una llamada por unidad"


def test_get_hw_types_called_with_empty_params(monkeypatch):
    """Contrato: core/get_hw_types se llama con params={} (sin ignorelicense, etc.)."""
    captured = {}

    def fake_call(self, svc, params, **kwargs):
        captured["svc"] = svc
        captured["params"] = params
        return [{"id": 1, "name": "Ruptela Eco5"}]

    monkeypatch.setattr(WialonClient, "_call", fake_call)
    client = WialonClient("tok", "http://host")
    client.get_hw_types()
    assert captured["svc"] == "core/get_hw_types"
    assert captured["params"] == {}
    assert "ignorelicense" not in captured["params"]


def test_wialon_client_has_no_per_unit_hw_method():
    """No existe un método de resolución de hw por unidad ni de usuarios."""
    assert hasattr(WialonClient, "get_hw_types")  # catálogo masivo
    assert not hasattr(WialonClient, "search_users")  # ya no se usan usuarios
    for attr in dir(WialonClient):
        assert "unit_hw" not in attr.lower()


# --- Conciliación (total = incluidas + excluidas + errores) --------------- #
def test_unit_reconciliation(rules):
    """total devuelto = incluidas + excluidas + errores irrecuperables."""
    from conftest import NOW_TS, TZ
    from dumax_fleet_health.classification import process_units
    from dumax_fleet_health.comparisons import apply_comparisons, assemble_run_result
    from dumax_fleet_health.config import (
        ExclusionEntry,
        Exclusions,
        load_device_lifecycle,
    )

    units = mock_data.units(NOW_TS)
    units.append({"nm": "SIN-ID"})  # unidad malformada -> error irrecuperable
    total_from_wialon = len(units)

    rmap = build_resource_map(mock_data.resources())
    raw, errors = to_raw_units(units, rmap, {1: "Ruptela Eco5"})

    exclusions = Exclusions()
    # Excluir Partner Ejemplo (client_id = crt = 10000001).
    exclusions.clients["10000001"] = ExclusionEntry("10000001", "Ejemplo", None, None)

    processed = process_units(
        raw, rules, exclusions, now_ts=NOW_TS, tz=TZ, snapshot_date="2024-01-15",
        device_lifecycle=load_device_lifecycle("config/device_lifecycle.yml"))
    apply_comparisons(processed, {}, rules)
    result = assemble_run_result(units=processed, errors=errors, missing_ids=[],
                                 snapshot_date="2024-01-15",
                                 generated_at_local="x", rules=rules)

    included = sum(1 for u in result.units if not u.is_excluded)
    excluded = result.total_excluded
    assert total_from_wialon == included + excluded + len(result.errors)
    assert len(result.errors) == 1  # la unidad sin id


# --- Pipeline mock end-to-end --------------------------------------------- #
def test_pipeline_mock_end_to_end(monkeypatch, tmp_path):
    """Corre en mock sin token y el correo queda en dry-run."""
    monkeypatch.setenv("MOCK", "true")
    monkeypatch.delenv("WIALON_TOKEN", raising=False)
    monkeypatch.setenv("EMAIL_DRY_RUN", "true")
    config = load_config()
    assert config.wialon_token is None

    result = pipeline.run_pipeline(
        config, data_dir=tmp_path / "data", reports_dir=tmp_path / "rep"
    )
    latest = tmp_path / "rep" / "latest"
    for name in ("REPORTE_LOGISTICA.xlsx", "REPORTE_LOGISTICA.html",
                 "REPORTE_LOGISTICA.md", "incidencias.csv"):
        assert (latest / name).exists()
    unknown = sum(1 for u in result.units if u.device_type_name == "DESCONOCIDO")
    unresolved = sum(1 for u in result.units if u.client_name == "CLIENTE_NO_RESUELTO")
    assert unknown == 1  # BETA-02 (hw=999)
    assert unresolved == 1  # ND-01 (crt sin recurso)


def test_pipeline_handles_empty_units(monkeypatch, tmp_path):
    """El pipeline funciona con cero unidades."""
    monkeypatch.setenv("MOCK", "true")
    monkeypatch.delenv("WIALON_TOKEN", raising=False)
    monkeypatch.setattr(mock_data, "units", lambda now_ts: [])
    config = load_config()
    result = pipeline.run_pipeline(
        config, data_dir=tmp_path / "data", reports_dir=tmp_path / "rep"
    )
    assert result.total_units == 0
    assert (tmp_path / "rep" / "latest" / "REPORTE_LOGISTICA.xlsx").exists()


# --- Sin secretos ni coordenadas ------------------------------------------ #
def test_redacting_filter_hides_secrets():
    """El filtro de logging redacta token y sid."""
    flt = _RedactingFilter(["SECRET-TOKEN", "SID-123"])
    record = logging.LogRecord(
        "x", logging.INFO, __file__, 1,
        "login token=SECRET-TOKEN sid=SID-123", None, None,
    )
    flt.filter(record)
    msg = record.getMessage()
    assert "SECRET-TOKEN" not in msg and "SID-123" not in msg
    assert "[REDACTED]" in msg


def test_mock_reports_have_no_coordinates(monkeypatch, tmp_path):
    """Las coordenadas del mock no llegan a los reportes."""
    monkeypatch.setenv("MOCK", "true")
    monkeypatch.delenv("WIALON_TOKEN", raising=False)
    config = load_config()
    pipeline.run_pipeline(config, data_dir=tmp_path / "data", reports_dir=tmp_path / "rep")
    latest = tmp_path / "rep" / "latest"
    for name in ("REPORTE_LOGISTICA.html", "REPORTE_LOGISTICA.md", "incidencias.csv"):
        text = (latest / name).read_text(encoding="utf-8")
        assert LAT not in text and LON not in text
