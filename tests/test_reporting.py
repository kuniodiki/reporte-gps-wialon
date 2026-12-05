"""Pruebas de generación de reportes (escape HTML y DataFrames vacíos)."""

from __future__ import annotations

from dumax_fleet_health.reporting.csv_report import generate_csv
from dumax_fleet_health.reporting.excel_report import generate_excel
from dumax_fleet_health.reporting.html_report import generate_html
from dumax_fleet_health.reporting.markdown_report import generate_markdown

from conftest import build_result, make_raw_unit


def test_html_escapes_dynamic_content(rules, tmp_path):
    units = [make_raw_unit(1, hours_ago=100, unit_name="<script>alert(1)</script>")]
    result = build_result(units, rules)
    out = tmp_path / "report.html"
    generate_html(result, out)
    content = out.read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in content
    assert "&lt;script&gt;" in content


def test_reports_with_empty_data(rules, tmp_path):
    result = build_result([], rules)
    # Ninguno debe fallar con datos vacíos.
    generate_excel(result, tmp_path / "r.xlsx")
    generate_html(result, tmp_path / "r.html")
    generate_markdown(result, tmp_path / "r.md")
    generate_csv(result, tmp_path / "r.csv")
    assert (tmp_path / "r.xlsx").exists()
    assert (tmp_path / "r.html").exists()
    assert (tmp_path / "r.md").exists()
    assert (tmp_path / "r.csv").exists()


def test_excel_has_expected_sheets(rules, tmp_path):
    import openpyxl

    units = [make_raw_unit(1, hours_ago=100), make_raw_unit(2, hours_ago=1)]
    result = build_result(units, rules)
    path = tmp_path / "r.xlsx"
    generate_excel(result, path)
    wb = openpyxl.load_workbook(path)
    assert "Resumen General" in wb.sheetnames
    assert "Casos Criticos" in wb.sheetnames
    assert "Detalle Completo" in wb.sheetnames


def test_excel_handles_none_numeric_columns(rules, tmp_path):
    """Regresión CI/pandas 3.0: columnas con None/NaN (nunca transmitió, sin hw)
    no deben romper el cálculo de ancho de columna (antes: len(float))."""
    units = [
        make_raw_unit(1, hours_ago=None, device_type_id=None, device_type_name="DESCONOCIDO"),
        make_raw_unit(2, hours_ago=100),
    ]
    result = build_result(units, rules)
    path = tmp_path / "r.xlsx"
    generate_excel(result, path)  # no debe lanzar TypeError
    assert path.exists()


def test_markdown_is_aggregated(rules, tmp_path):
    units = [make_raw_unit(1, hours_ago=100, uid="SECRET-UID", unit_name="SECRET-UNIT")]
    result = build_result(units, rules)
    out = tmp_path / "r.md"
    generate_markdown(result, out)
    content = out.read_text(encoding="utf-8")
    # El Markdown agregado no debe filtrar UIDs ni nombres de unidad.
    assert "SECRET-UID" not in content
    assert "SECRET-UNIT" not in content
