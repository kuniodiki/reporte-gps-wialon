"""Pruebas del estado sanitizado de CI y su uso en comparaciones cross-run.

Sin llamadas reales de red. El estado de CI solo contiene campos mínimos no
identificables y permite reconstruir las comparaciones entre ejecuciones.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dumax_fleet_health import pipeline
from dumax_fleet_health.ci_state import (
    CI_STATE_RELPATH,
    SCHEMA_VERSION,
    _UNIT_KEYS,
    _cli,
    build_ci_state,
    ci_state_path,
    load_ci_state,
    save_ci_state,
    validate_state,
)
from dumax_fleet_health.classification import process_units
from dumax_fleet_health.comparisons import apply_comparisons, assemble_run_result
from dumax_fleet_health.config import ExclusionEntry, Exclusions, load_config
from dumax_fleet_health.history import PreviousState

from conftest import NOW_TS, TZ, build_result, make_raw_unit

DAY1 = "2024-01-14"
DAY2 = "2024-01-15"


def _processed(raw_units, rules, snapshot_date):
    return process_units(
        raw_units, rules, Exclusions(), now_ts=NOW_TS, tz=TZ, snapshot_date=snapshot_date
    )


def _day2_result(day1_units, day2_raw, rules, tmp_path):
    """Guarda el estado del día 1 en JSON, lo restaura y compara el día 2."""
    p = tmp_path / "current_state.json"
    save_ci_state(day1_units, p, DAY1)
    prev = load_ci_state(p, current_date=DAY2)
    processed = _processed(day2_raw, rules, DAY2)
    missing = apply_comparisons(processed, prev, rules)
    result = assemble_run_result(
        units=processed, errors=[], missing_ids=missing,
        snapshot_date=DAY2, generated_at_local="x", rules=rules,
    )
    return result, missing


# --- 1-4: carga / validación ---------------------------------------------- #
def test_first_run_no_history(tmp_path):
    assert load_ci_state(tmp_path / "nope.json") == {}


def test_valid_history_roundtrip(rules, tmp_path):
    day1 = build_result([make_raw_unit(1, hours_ago=100)], rules)  # CRITICO
    p = tmp_path / "s.json"
    save_ci_state(day1.units, p, DAY1)
    state = load_ci_state(p, current_date=DAY2)
    assert 1 in state and state[1].status == "CRITICO"
    assert state[1].priority == 3


def test_corrupt_json_is_ignored(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{ esto no es json", encoding="utf-8")
    assert load_ci_state(p) == {}


def test_unsupported_schema_version_ignored(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"schema_version": 999, "units": []}), encoding="utf-8")
    assert load_ci_state(p) == {}
    assert validate_state({"schema_version": 999, "units": []}) is not None


def test_same_or_future_date_not_used(rules, tmp_path):
    """El estado cuya fecha no es anterior al corte no se usa (evita auto-comparación)."""
    day1 = build_result([make_raw_unit(1, hours_ago=100)], rules)
    p = tmp_path / "s.json"
    save_ci_state(day1.units, p, DAY2)  # misma fecha que el corte
    assert load_ci_state(p, current_date=DAY2) == {}


# --- 5-11: transiciones vía round-trip JSON ------------------------------- #
def test_new_unit(rules, tmp_path):
    day1 = build_result([], rules)  # sin unidades
    result, _ = _day2_result(day1.units, [make_raw_unit(1, hours_ago=1)], rules, tmp_path)
    assert result.units[0].is_new_unit is True


def test_new_incident(rules, tmp_path):
    day1 = build_result([make_raw_unit(1, hours_ago=1)], rules)  # OPERANDO
    result, _ = _day2_result(day1.units, [make_raw_unit(1, hours_ago=30)], rules, tmp_path)
    assert result.units[0].is_new_incident is True


def test_recovery(rules, tmp_path):
    day1 = build_result([make_raw_unit(1, hours_ago=100)], rules)  # CRITICO
    result, _ = _day2_result(day1.units, [make_raw_unit(1, hours_ago=1)], rules, tmp_path)
    assert result.units[0].is_recovered is True


def test_escalation(rules, tmp_path):
    day1 = build_result([make_raw_unit(1, hours_ago=30)], rules)  # PREVENTIVO (prio 1)
    result, _ = _day2_result(day1.units, [make_raw_unit(1, hours_ago=100)], rules, tmp_path)
    assert result.units[0].is_escalated is True


def test_reincidence(rules, tmp_path):
    # Día 1: la unidad se RECUPERA (venía de CRITICO) -> is_recovered True.
    day1 = build_result(
        [make_raw_unit(1, hours_ago=1)], rules,
        previous_state={1: PreviousState("CRITICO", 3, consecutive_offline_days=4, is_recovered=False)},
    )
    assert day1.units[0].is_recovered is True
    # Día 2: vuelve a fallar -> reincidencia.
    result, _ = _day2_result(day1.units, [make_raw_unit(1, hours_ago=30)], rules, tmp_path)
    assert result.units[0].is_recurrent is True


def test_consecutive_offline_days_increment(rules, tmp_path):
    day1 = build_result(
        [make_raw_unit(1, hours_ago=100)], rules,
        previous_state={1: PreviousState("CRITICO", 3, consecutive_offline_days=2, is_recovered=False)},
    )
    assert day1.units[0].consecutive_offline_days == 3
    result, _ = _day2_result(day1.units, [make_raw_unit(1, hours_ago=100)], rules, tmp_path)
    assert result.units[0].consecutive_offline_days == 4


def test_missing_unit(rules, tmp_path):
    day1 = build_result([make_raw_unit(1, hours_ago=1), make_raw_unit(2, hours_ago=100)], rules)
    result, missing = _day2_result(day1.units, [make_raw_unit(1, hours_ago=1)], rules, tmp_path)
    assert 2 in missing


# --- 12-13: flota vacía y conciliación ------------------------------------ #
def test_empty_fleet(rules, tmp_path):
    day1 = build_result([], rules)
    p = tmp_path / "s.json"
    save_ci_state(day1.units, p, DAY1)
    assert json.loads(p.read_text(encoding="utf-8"))["units"] == []
    assert load_ci_state(p, current_date=DAY2) == {}


def test_reconciliation_with_state(rules, tmp_path):
    day1 = build_result([make_raw_unit(i, hours_ago=100) for i in range(3)], rules)
    result, _ = _day2_result(
        day1.units, [make_raw_unit(i, hours_ago=100) for i in range(3)], rules, tmp_path
    )
    included = sum(1 for u in result.units if not u.is_excluded)
    assert result.total_units == included + result.total_excluded + len(result.errors)


# --- 14: fallo del pipeline impide publicar estado ------------------------ #
def test_pipeline_failure_does_not_publish_state(monkeypatch, tmp_path):
    monkeypatch.setenv("MOCK", "true")
    monkeypatch.delenv("WIALON_TOKEN", raising=False)
    config = load_config()

    def boom(*args, **kwargs):
        raise RuntimeError("fallo simulado de reporte")

    # generate_csv corre ANTES de save_ci_state; si falla, no se publica estado.
    monkeypatch.setattr(pipeline, "generate_csv", boom)
    with pytest.raises(RuntimeError):
        pipeline.run_pipeline(config, data_dir=tmp_path / "data", reports_dir=tmp_path / "rep")
    assert not ci_state_path(tmp_path / "data").exists()


# --- 15-20: privacidad del JSON ------------------------------------------- #
def test_ci_state_has_no_sensitive_data(rules):
    units = [make_raw_unit(
        1, hours_ago=100, unit_name="SECRET-UNIT", uid="SECRET-UID",
        client_name="SECRET-CLIENT", device_type_name="SECRET-DEVICE",
    )]
    result = build_result(units, rules)
    state = build_ci_state(result.units, DAY1)
    blob = json.dumps(state, ensure_ascii=False).lower()
    for forbidden in ("secret-unit", "secret-uid", "secret-client", "secret-device",
                      "token", "sid", "lat", "lon", "pos", "client_name", "account"):
        assert forbidden not in blob, f"fuga: {forbidden}"
    # Lista blanca exacta de claves por unidad.
    for u in state["units"]:
        assert set(u.keys()) == set(_UNIT_KEYS)
    assert state["schema_version"] == SCHEMA_VERSION


# --- 21-22: workflow (rama, artifact, modo seguro) ------------------------ #
def _workflow_text() -> str:
    return (Path(__file__).resolve().parents[1] / ".github" / "workflows"
            / "reporte_diario.yml").read_text(encoding="utf-8")


def test_workflow_contract():
    wf = _workflow_text()
    # 21: la restauración se limita a la rama actual.
    assert "github.ref_name" in wf and "--branch" in wf
    # Artifact sanitizado y retención; no degradar if-no-files-found.
    assert "dumax-history" in wf
    assert "retention-days: 90" in wf
    assert "if-no-files-found: error" in wf
    # Un solo schedule / workflow_dispatch; sin trigger push.
    assert wf.count("schedule:") == 1
    assert wf.count("workflow_dispatch:") == 1  # un único trigger (las expr. usan comillas)
    assert wf.count("- cron:") == 1
    assert "\n  push:" not in wf and "\non:\n  push" not in wf
    # Concurrencia por rama y permisos para leer artifacts.
    assert "group: dumax-fleet-health-${{ github.ref }}" in wf
    assert "actions: read" in wf
    # No se sube la carpeta data completa.
    assert "path: data\n" not in wf


def test_workflow_schedule_minute_17():
    """Horario: ~08:17 hora del centro de México => 14:17 UTC (no al inicio de hora)."""
    wf = _workflow_text()
    assert 'cron: "17 14 * * *"' in wf
    assert 'cron: "0 14 * * *"' not in wf


def test_workflow_send_email_input():
    """Input booleano send_email con default false en workflow_dispatch."""
    wf = _workflow_text()
    assert "send_email:" in wf
    assert "type: boolean" in wf
    assert "default: false" in wf
    # El input solo afecta a la ejecución manual.
    assert "github.event_name == 'workflow_dispatch' && inputs.send_email" in wf


def test_workflow_email_enabled_variable():
    """Programado solo envía correo real si la variable EMAIL_ENABLED == 'true'."""
    wf = _workflow_text()
    assert "github.event_name == 'schedule' && vars.EMAIL_ENABLED == 'true'" in wf


def test_workflow_email_dry_run_is_safe_default():
    """EMAIL_DRY_RUN es la negación de la condición de envío real (seguro por defecto)."""
    wf = _workflow_text()
    # La condición de envío real aparece negada para EMAIL_DRY_RUN.
    assert "EMAIL_DRY_RUN:" in wf
    assert "${{ !(" in wf
    # EMAIL_ALWAYS_SEND solo es true cuando se permite el envío real.
    assert "EMAIL_ALWAYS_SEND:" in wf


def test_workflow_credentials_and_recipients_mapping():
    """Credenciales como secretos; destinatarios y config no sensible como variables."""
    wf = _workflow_text()
    # Credenciales (secretos) con los nombres requeridos por DUMAX.
    assert "SMTP_USER: ${{ secrets.MAIL_USERNAME }}" in wf
    assert "SMTP_PASSWORD: ${{ secrets.MAIL_PASSWORD }}" in wf
    assert "WIALON_TOKEN: ${{ secrets.WIALON_TOKEN }}" in wf
    # Destinatarios y config no sensible desde variables de repositorio.
    assert "EMAIL_TO: ${{ vars.EMAIL_TO }}" in wf
    assert "EMAIL_CC: ${{ vars.EMAIL_CC }}" in wf
    assert "EMAIL_FROM: ${{ vars.EMAIL_FROM }}" in wf
    # Nunca destinatarios ni credenciales del lado equivocado.
    assert "EMAIL_TO: ${{ secrets" not in wf
    assert "secrets.SMTP_PASSWORD" not in wf


def test_workflow_generates_and_verifies_before_upload():
    """8,9: ruta compartida; verificación antes del upload; pipefail; diagnóstico."""
    wf = _workflow_text()
    # 9: workflow y Python comparten EXACTAMENTE la misma ruta.
    assert CI_STATE_RELPATH in wf
    # 'set -o pipefail' para no enmascarar el exit code de main.py.
    assert "set -o pipefail" in wf
    # Paso de diagnóstico de nombres de archivo (sin cat).
    assert "find data/ci_state" in wf
    assert "cat " not in wf  # nunca se hace cat del JSON
    # 8: la verificación (validate) ocurre ANTES del upload-artifact.
    assert "Verificar historial sanitizado" in wf
    assert "ci_state validate" in wf
    pos_verify = wf.index("Verificar historial sanitizado")
    pos_upload = wf.index("upload-artifact")
    assert pos_verify < pos_upload, "la verificación debe ir antes del upload"


def test_workflow_path_matches_python_path(tmp_path):
    """9: ci_state_path bajo un data_dir 'data' coincide con CI_STATE_RELPATH."""
    p = ci_state_path(tmp_path / "data")
    assert p.as_posix().endswith(CI_STATE_RELPATH)


def test_save_creates_missing_dir_and_exact_path(rules, tmp_path):
    """2,3: el directorio inexistente se crea y se escribe en la ruta esperada."""
    data_dir = tmp_path / "data"  # no existe aún
    result = build_result([make_raw_unit(1, hours_ago=100)], rules)
    out = ci_state_path(data_dir)
    save_ci_state(result.units, out, "2024-01-15")
    assert out.exists()
    assert out == data_dir / "ci_state" / "current_state.json"


def test_save_is_atomic_no_leftover_tmp(rules, tmp_path):
    """La escritura atómica no deja archivos temporales y produce JSON válido."""
    out = tmp_path / "ci_state" / "current_state.json"
    result = build_result([make_raw_unit(1, hours_ago=100)], rules)
    save_ci_state(result.units, out, "2024-01-15")
    leftovers = list(out.parent.glob(".current_state.*"))
    assert leftovers == []
    assert validate_state(json.loads(out.read_text(encoding="utf-8"))) is None


def test_pipeline_mock_first_run_generates_state(monkeypatch, tmp_path):
    """1,4: primera ejecución (sin estado previo) genera current_state.json."""
    monkeypatch.setenv("MOCK", "true")
    monkeypatch.delenv("WIALON_TOKEN", raising=False)
    config = load_config()
    data_dir = tmp_path / "data"
    assert not ci_state_path(data_dir).exists()  # sin estado previo
    pipeline.run_pipeline(config, data_dir=data_dir, reports_dir=tmp_path / "rep")
    out = ci_state_path(data_dir)
    assert out.exists()
    assert validate_state(json.loads(out.read_text(encoding="utf-8"))) is None


def test_validate_rejects_extra_unit_fields():
    """10: un JSON con campos no permitidos por unidad se considera inválido."""
    bad = {"schema_version": 1, "snapshot_date": "2024-01-15", "units": [
        {"unit_id": 1, "status": "OPERANDO", "priority": 0, "uid": "SECRET"}]}
    assert validate_state(bad) is not None


REASON = "Partner fuera del alcance operativo"


def _partner_excl():
    return Exclusions(clients={"777": ExclusionEntry("777", REASON, None, None)})


def test_pipeline_ci_state_excludes_partner(monkeypatch, tmp_path):
    """1,2: el estado CI contiene solo operativas; ninguna excluida (mock: 1 partner)."""
    monkeypatch.setenv("MOCK", "true")
    monkeypatch.delenv("WIALON_TOKEN", raising=False)
    config = load_config()
    result = pipeline.run_pipeline(
        config, data_dir=tmp_path / "data", reports_dir=tmp_path / "rep"
    )
    state = json.loads(ci_state_path(tmp_path / "data").read_text(encoding="utf-8"))
    ids = {u["unit_id"] for u in state["units"]}
    assert len(state["units"]) == result.evaluated_units  # = operativas incluidas
    assert result.total_excluded > 0
    excluded_ids = {u.unit_id for u in result.units if u.is_excluded}
    assert excluded_ids and not (excluded_ids & ids)  # ninguna excluida en el estado


def test_large_partner_fleet_does_not_grow_state(rules, tmp_path):
    """2: una flota partner grande no aumenta el conteo del estado CI."""
    partner = [make_raw_unit(1000 + i, client_id=777, hours_ago=100) for i in range(50)]
    real = [make_raw_unit(1, hours_ago=1), make_raw_unit(2, hours_ago=100)]
    result = build_result(partner + real, rules, exclusions=_partner_excl())
    ci_units = [u for u in result.units if not u.is_excluded]  # filtro del pipeline
    out = tmp_path / "s.json"
    save_ci_state(ci_units, out, DAY1)
    state = json.loads(out.read_text(encoding="utf-8"))
    assert len(state["units"]) == 2  # solo las reales, no las 50 partner


def test_partner_absent_not_reported_missing(rules, tmp_path):
    """3: una unidad partner ausente no se reporta como ausente."""
    day1 = build_result(
        [make_raw_unit(1, hours_ago=100), make_raw_unit(2, client_id=777, hours_ago=100)],
        rules, exclusions=_partner_excl(),
    )
    ci_units = [u for u in day1.units if not u.is_excluded]
    p = tmp_path / "s.json"
    save_ci_state(ci_units, p, DAY1)
    prev = load_ci_state(p, current_date=DAY2)
    assert set(prev.keys()) == {1}  # la partner (2) nunca entró al historial
    # Día 2: la partner desaparece; NO debe contarse como ausente.
    day2 = _processed([make_raw_unit(1, hours_ago=100)], rules, DAY2)
    missing = apply_comparisons(day2, prev, rules)
    assert 2 not in missing


def test_partner_state_change_not_counted(rules):
    """4,5: cambio/recuperación de una partner no genera incidencia ni recuperación."""
    excl = _partner_excl()
    # Pasaría de OPERANDO a offline (sería nueva incidencia si contara).
    inc = build_result([make_raw_unit(2, client_id=777, hours_ago=100)], rules,
                       exclusions=excl, previous_state={2: PreviousState("OPERANDO", 0, 0, False)})
    assert inc.total_new_incidents == 0
    # Vendría de CRITICO a OPERANDO (sería recuperación si contara).
    rec = build_result([make_raw_unit(2, client_id=777, hours_ago=1)], rules,
                       exclusions=excl, previous_state={2: PreviousState("CRITICO", 3, 4, False)})
    assert rec.total_recovered == 0


def test_operational_units_keep_history(rules, tmp_path):
    """6: las operativas SÍ conservan comparación histórica con el estado filtrado."""
    day1 = build_result(
        [make_raw_unit(1, hours_ago=1), make_raw_unit(2, client_id=777, hours_ago=1)],
        rules, exclusions=_partner_excl(),
    )
    ci_units = [u for u in day1.units if not u.is_excluded]
    p = tmp_path / "s.json"
    save_ci_state(ci_units, p, DAY1)
    prev = load_ci_state(p, current_date=DAY2)
    day2 = _processed([make_raw_unit(1, hours_ago=30)], rules, DAY2)  # operativa -> offline
    apply_comparisons(day2, prev, rules)
    assert day2[0].is_new_incident is True  # la operativa sí compara


def _processed_excl(raw_units, rules, snapshot_date, exclusions):
    return process_units(
        raw_units, rules, exclusions, now_ts=NOW_TS, tz=TZ, snapshot_date=snapshot_date
    )


def test_migration_partner_present_not_missing_nor_compared(rules):
    """Migración: el estado anterior (artifact viejo) incluye una unidad partner.

    Esa partner sigue llegando de Wialon (ahora como excluida): no debe contarse
    como ausente ni recibir banderas de comparación.
    """
    excl = _partner_excl()
    # Estado previo estilo artifact viejo: incluye la partner (2) como si fuera flota.
    prev = {
        1: PreviousState("CRITICO", 3, 4, False),
        2: PreviousState("OPERANDO", 0, 0, False),  # partner en el estado viejo
    }
    current = _processed_excl(
        [make_raw_unit(1, hours_ago=100), make_raw_unit(2, client_id=777, hours_ago=100)],
        rules, DAY2, excl,
    )
    missing = apply_comparisons(current, prev, rules)
    assert 2 not in missing  # partner presente-pero-excluida no es ausente
    partner = next(u for u in current if u.unit_id == 2)
    assert partner.is_excluded
    assert not partner.is_new_incident and not partner.is_new_unit
    assert not partner.is_escalated and not partner.is_recurrent
    assert partner.consecutive_offline_days == 0


def test_migration_partner_absent_not_reported_missing(rules):
    """Migración: una partner del estado viejo que ya no llega sigue presente como
    excluida en la flota actual; no se reporta como ausente."""
    excl = _partner_excl()
    prev = {1: PreviousState("OPERANDO", 0, 0, False), 2: PreviousState("CRITICO", 3, 5, False)}
    # La partner (2) sigue en Wialon (excluida); la operativa 1 sí está.
    current = _processed_excl(
        [make_raw_unit(1, hours_ago=1), make_raw_unit(2, client_id=777, hours_ago=100)],
        rules, DAY2, excl,
    )
    missing = apply_comparisons(current, prev, rules)
    assert missing == []  # ni la partner ni nadie ausente


def test_migration_excluded_recovery_not_counted(rules):
    """Una partner que pasaría de offline a online NO genera recuperación."""
    excl = _partner_excl()
    prev = {2: PreviousState("CRITICO", 3, 4, False)}
    current = _processed_excl([make_raw_unit(2, client_id=777, hours_ago=1)], rules, DAY2, excl)
    apply_comparisons(current, prev, rules)
    assert current[0].is_excluded and current[0].is_recovered is False


def test_migration_excluded_escalation_not_counted(rules):
    """Una partner cuya prioridad sube NO se marca como escalada."""
    excl = _partner_excl()
    prev = {2: PreviousState("PREVENTIVO", 1, 0, False)}
    current = _processed_excl([make_raw_unit(2, client_id=777, hours_ago=100)], rules, DAY2, excl)
    apply_comparisons(current, prev, rules)
    assert current[0].is_excluded and current[0].is_escalated is False


def test_cli_validate_reports_count(rules, tmp_path, capsys):
    """7: la CLI valida e informa el conteo sin imprimir contenido sensible."""
    out = tmp_path / "s.json"
    result = build_result([make_raw_unit(1, hours_ago=100, uid="SECRET-UID")], rules)
    save_ci_state(result.units, out, "2024-01-15")
    rc = _cli(["validate", str(out)])
    captured = capsys.readouterr().out
    assert rc == 0
    assert "Estado CI válido" in captured
    assert "Cantidad de unidades: 1" in captured
    assert "SECRET-UID" not in captured
