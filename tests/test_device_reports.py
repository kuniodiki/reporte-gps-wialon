"""Pruebas de tipo de dispositivo, vigencia del hardware y su presencia en reportes.

Cubre: resolución de Device type, separación conectividad/hardware, columnas en
Excel/HTML/CSV/correo, Markdown agregado y ausencia de coordenadas.
"""

from __future__ import annotations

import openpyxl

from dumax_fleet_health.classification import process_units
from dumax_fleet_health.comparisons import assemble_run_result
from dumax_fleet_health.config import Exclusions, load_device_lifecycle
from dumax_fleet_health.normalization import (
    build_device_type_map,
    resolve_device_type,
    to_raw_units,
)
from dumax_fleet_health.reporting.csv_report import generate_csv
from dumax_fleet_health.reporting.excel_report import generate_excel
from dumax_fleet_health.reporting.html_report import generate_html, render_email_html
from dumax_fleet_health.reporting.markdown_report import generate_markdown

from conftest import build_result, make_raw_unit

# Coordenada ficticia: NUNCA debe aparecer en ningún reporte.
LAT = "19.4326"
LON = "-99.1332"


def _policy():
    return load_device_lifecycle("config/device_lifecycle.yml")  # cae al *.example.yml


def _varied_units():
    """Unidades que ejercen los cuatro caminos de vigencia + nombres/UID legibles."""
    return [
        make_raw_unit(
            1, hours_ago=100, unit_name="UNIDAD-VIGENTE", uid="UID-AAA",
            device_type_id=3, device_type_name="TIPO DE DISPOSITIVO DE EJEMPLO",
        ),
        make_raw_unit(
            2, hours_ago=200, unit_name="UNIDAD-OBSOLETA", uid="UID-BBB",
            device_type_id=4, device_type_name="TIPO ANTIGUO DE EJEMPLO",
        ),
        make_raw_unit(
            3, hours_ago=100, unit_name="UNIDAD-DESCONOCIDA", uid="UID-CCC",
            device_type_id=None, device_type_name="DESCONOCIDO",
        ),
        make_raw_unit(
            4, hours_ago=80, unit_name="UNIDAD-RUPTELA", uid="UID-DDD",
            device_type_id=1, device_type_name="Ruptela Eco5",
        ),
    ]


def _result(rules):
    return build_result(_varied_units(), rules, device_lifecycle=_policy())


# --- Resolución de Device type (checks 5, 6, 9, 10) ----------------------- #
def test_device_type_id_resolves_to_name():
    """check 6: device_type_id -> nombre correcto desde el catálogo."""
    catalog = [{"id": 1, "name": "Ruptela Eco5"}, {"id": 2, "name": "Queclink GV300"}]
    mapping = build_device_type_map(catalog)
    assert mapping[1] == "Ruptela Eco5"
    type_id, name = resolve_device_type({"hw": 2}, mapping)
    assert (type_id, name) == (2, "Queclink GV300")


def test_unknown_id_becomes_desconocido():
    """check 9 (parte 1): un hw fuera del catálogo -> DESCONOCIDO, id conservado."""
    mapping = build_device_type_map([{"id": 1, "name": "Ruptela Eco5"}])
    type_id, name = resolve_device_type({"hw": 999}, mapping)
    assert name == "DESCONOCIDO"
    assert type_id == 999  # se conserva para diagnóstico


def test_unknown_device_lifecycle(rules):
    """check 9 (parte 2): DESCONOCIDO -> POR_REVISAR / VALIDAR_MODELO."""
    units = [make_raw_unit(1, hours_ago=100, device_type_id=None,
                           device_type_name="DESCONOCIDO")]
    result = build_result(units, rules, device_lifecycle=_policy())
    u = result.units[0]
    assert u.device_type_name == "DESCONOCIDO"
    assert u.device_lifecycle_status == "POR_REVISAR"
    assert u.device_recommended_action == "VALIDAR_MODELO"


def test_unconfigured_type_is_por_revisar(rules):
    """check 10: un tipo real no configurado queda POR_REVISAR (no se inventa estado)."""
    units = [make_raw_unit(1, hours_ago=100, device_type_name="Ruptela Eco5")]
    result = build_result(units, rules, device_lifecycle=_policy())
    assert result.units[0].device_lifecycle_status == "POR_REVISAR"


def test_offline_does_not_imply_obsolete(rules):
    """Conectividad != vigencia: una unidad muy offline con tipo vigente sigue VIGENTE."""
    units = [make_raw_unit(1, hours_ago=1000,
                           device_type_name="TIPO DE DISPOSITIVO DE EJEMPLO")]
    result = build_result(units, rules, device_lifecycle=_policy())
    u = result.units[0]
    assert u.status == "FUERA_DE_SERVICIO"
    assert u.device_lifecycle_status == "VIGENTE"


# --- Presencia en reportes (checks 1-4, 11-14) ---------------------------- #
def test_excel_contains_name_uid_type_status_action(rules, tmp_path):
    """checks 1 y 11."""
    out = tmp_path / "r.xlsx"
    generate_excel(_result(rules), out)
    wb = openpyxl.load_workbook(out)
    assert "Inventario Hardware" in wb.sheetnames
    text = "\n".join(
        str(c.value)
        for ws in wb.worksheets
        for row in ws.iter_rows()
        for c in row
        if c.value is not None
    )
    assert "UNIDAD-OBSOLETA" in text and "UID-BBB" in text
    assert "TIPO ANTIGUO DE EJEMPLO" in text
    assert "OBSOLETO" in text and "RENOVAR" in text
    assert "Tipo de dispositivo" in text  # encabezado en español


def test_html_contains_name_uid_type_status_action(rules, tmp_path):
    """checks 2 y 12."""
    out = tmp_path / "r.html"
    generate_html(_result(rules), out)
    content = out.read_text(encoding="utf-8")
    assert "UNIDAD-OBSOLETA" in content and "UID-BBB" in content
    assert "TIPO ANTIGUO DE EJEMPLO" in content
    assert "OBSOLETO" in content and "RENOVAR" in content
    assert "Tipo de dispositivo" in content
    # Secciones requeridas.
    for heading in ("Equipos marcados para renovar", "Tipos de dispositivo desconocidos",
                    "Equipos pendientes de validar"):
        assert heading in content


def test_csv_contains_internal_fields(rules, tmp_path):
    """checks 3 y 13."""
    out = tmp_path / "r.csv"
    generate_csv(_result(rules), out)
    content = out.read_text(encoding="utf-8")
    header = content.splitlines()[0]
    for field in ("unit_name", "uid", "device_type_id", "device_type_name",
                  "device_lifecycle_status", "device_recommended_action"):
        assert field in header
    assert "UNIDAD-OBSOLETA" in content and "UID-BBB" in content
    assert "TIPO ANTIGUO DE EJEMPLO" in content and "RENOVAR" in content


def test_email_contains_name_uid_type_status_action(rules):
    """checks 4 y 14."""
    body = render_email_html(_result(rules), github_run_url=None)
    assert "UNIDAD-OBSOLETA" in body and "UID-BBB" in body
    assert "TIPO ANTIGUO DE EJEMPLO" in body
    assert "OBSOLETO" in body and "RENOVAR" in body
    assert "Tipo de dispositivo" in body


def test_email_limits_to_25_rows(rules):
    """El cuerpo del correo limita a 25 casos e indica los adicionales."""
    units = [make_raw_unit(i, hours_ago=100, unit_name=f"U-{i}", uid=f"UID-{i}")
             for i in range(40)]
    body = render_email_html(build_result(units, rules, device_lifecycle=_policy()), None)
    assert body.count("UID-") <= 25
    assert "adicional" in body  # indica cuántos más hay


# --- Markdown agregado (check 15) ----------------------------------------- #
def test_markdown_no_individual_data(rules, tmp_path):
    out = tmp_path / "r.md"
    generate_markdown(_result(rules), out)
    content = out.read_text(encoding="utf-8")
    # Nada individual: ni nombres de unidad, ni UID, ni tipo por unidad, ni id hw.
    for forbidden in ("UNIDAD-OBSOLETA", "UID-BBB", "TIPO ANTIGUO DE EJEMPLO",
                      "Ruptela Eco5", "UNIDAD-VIGENTE"):
        assert forbidden not in content
    # Sí incluye conteos agregados de vigencia.
    assert "Equipos obsoletos" in content
    assert "Tipos de dispositivo desconocidos" in content


# --- Sin coordenadas (checks 16, 17) -------------------------------------- #
def test_no_coordinates_reach_processed_model():
    """check 16: ninguna coordenada entra al modelo, aun si lmsg trae 'pos'."""
    unit = {
        "id": 1, "nm": "U", "uid": "UID", "hw": 1, "crt": 1001, "bact": 5001,
        "lmsg": {"t": 1_705_320_000, "pos": {"x": float(LON), "y": float(LAT)}},
    }
    raw, errors = to_raw_units([unit], {1001: "Cliente"}, {1: "Ruptela Eco5"})
    assert not errors
    serialized = str(raw[0].__dict__)
    assert LAT not in serialized and LON not in serialized
    assert raw[0].last_message_ts == 1_705_320_000  # el timestamp sí se conserva


def test_no_coordinates_in_reports(rules, tmp_path):
    """check 17: ninguna coordenada aparece en los reportes generados."""
    unit = {
        "id": 1, "nm": "U", "uid": "UID", "hw": 1, "crt": 1001, "bact": 5001,
        "lmsg": {"t": 1_705_320_000, "pos": {"x": float(LON), "y": float(LAT)}},
    }
    raw, _ = to_raw_units([unit], {1001: "Cliente"}, {1: "Ruptela Eco5"})
    from conftest import NOW_TS, TZ

    processed = process_units(
        raw, rules, Exclusions(),
        now_ts=NOW_TS, tz=TZ, snapshot_date="2024-01-15", device_lifecycle=_policy())
    result = assemble_run_result(
        units=processed, errors=[], missing_ids=[], snapshot_date="2024-01-15",
        generated_at_local="2024-01-15 06:00", rules=rules)

    generate_excel(result, tmp_path / "r.xlsx")
    generate_html(result, tmp_path / "r.html")
    generate_markdown(result, tmp_path / "r.md")
    generate_csv(result, tmp_path / "r.csv")
    email = render_email_html(result, None)

    for path in ("r.html", "r.md", "r.csv"):
        text = (tmp_path / path).read_text(encoding="utf-8")
        assert LAT not in text and LON not in text
    assert LAT not in email and LON not in email


# --- Sin duplicados por unit_id (check 19) -------------------------------- #
def test_no_duplicate_unit_ids_in_csv(rules, tmp_path):
    units = [make_raw_unit(1, hours_ago=100, uid="UID-X"),
             make_raw_unit(1, hours_ago=100, uid="UID-X")]  # mismo unit_id
    result = build_result(units, rules, device_lifecycle=_policy())
    out = tmp_path / "r.csv"
    generate_csv(result, out)
    body = out.read_text(encoding="utf-8").splitlines()[1:]  # sin header
    assert len([line for line in body if line.strip()]) == 1
