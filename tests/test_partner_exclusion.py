"""Pruebas de exclusión de flotas partner (p. ej. Partner Ejemplo).

El cliente se resuelve por ``bact``; un partner se excluye por ID de recurso
(``clients``) o por nombre de cliente exacto normalizado (``client_names``). Las
unidades excluidas se cuentan para conciliación pero NO participan en ningún
indicador operativo ni reporte salvo la hoja Excel "Exclusiones".
"""

from __future__ import annotations

import openpyxl

from dumax_fleet_health.config import (
    ExclusionEntry,
    Exclusions,
    load_device_lifecycle,
    normalize_name,
)
from dumax_fleet_health.reporting._common import (
    evaluated_units,
    excluded_units,
    hardware_inventory,
    incident_units,
)
from dumax_fleet_health.reporting.csv_report import generate_csv
from dumax_fleet_health.reporting.excel_report import generate_excel
from dumax_fleet_health.reporting.html_report import generate_html, render_email_html

from conftest import build_result, make_raw_unit

REASON = "Partner fuera del alcance operativo"


def _policy():
    return load_device_lifecycle("config/device_lifecycle.yml")


def _by_id(resource_id: int) -> Exclusions:
    return Exclusions(clients={str(resource_id): ExclusionEntry(str(resource_id), REASON, None, None)})


def _by_name(name: str) -> Exclusions:
    return Exclusions(client_names={normalize_name(name): ExclusionEntry(name, REASON, None, None)})


def test_excluded_by_bact_resource(rules):
    """1: una unidad cuyo bact (client_id) es partner queda excluida."""
    units = [make_raw_unit(1, client_id=777, hours_ago=100)]
    result = build_result(units, rules, exclusions=_by_id(777), device_lifecycle=_policy())
    u = result.units[0]
    assert u.is_excluded is True
    assert REASON in (u.exclusion_reason or "")


def test_crt_does_not_affect_exclusion(rules):
    """2: crt (creator_id) no influye; la exclusión depende de bact/nombre."""
    # Dos unidades, mismo bact partner, distinto creator_id.
    units = [
        make_raw_unit(1, client_id=777, creator_id=111, hours_ago=100),
        make_raw_unit(2, client_id=777, creator_id=999, hours_ago=100),
    ]
    result = build_result(units, rules, exclusions=_by_id(777), device_lifecycle=_policy())
    assert all(u.is_excluded for u in result.units)


def test_excluded_by_client_name(rules):
    """Defensa secundaria: exclusión por nombre de cliente exacto normalizado."""
    units = [make_raw_unit(1, client_name="Partner  Ejemplo", hours_ago=100)]  # espacios extra
    result = build_result(units, rules, exclusions=_by_name("Partner Ejemplo"),
                          device_lifecycle=_policy())
    assert result.units[0].is_excluded is True


def test_excluded_not_in_operational_collections(rules):
    """3-7: la unidad excluida no entra en evaluadas/incidentes/inventario."""
    units = [
        make_raw_unit(1, client_id=777, hours_ago=200, unit_name="PARTNER-1", uid="P-UID"),
        make_raw_unit(2, client_id=10, hours_ago=200, unit_name="REAL-1", uid="R-UID"),
    ]
    result = build_result(units, rules, exclusions=_by_id(777), device_lifecycle=_policy())
    assert [u.unit_id for u in evaluated_units(result)] == [2]
    assert all(u.unit_id != 1 for u in incident_units(result))
    inv_units = sum(r["total"] for r in hardware_inventory(result))
    assert inv_units == 1  # solo la unidad real
    assert [u.unit_id for u in excluded_units(result)] == [1]


def test_excluded_not_in_reports(rules, tmp_path):
    """4,5: no aparece en HTML ni CSV; 14: tampoco en el correo dry-run."""
    units = [
        make_raw_unit(1, client_id=777, hours_ago=200, unit_name="PARTNER-UNIT", uid="PARTNER-UID"),
        make_raw_unit(2, client_id=10, hours_ago=200, unit_name="REAL-UNIT", uid="REAL-UID"),
    ]
    result = build_result(units, rules, exclusions=_by_id(777), device_lifecycle=_policy())
    generate_html(result, tmp_path / "r.html")
    generate_csv(result, tmp_path / "r.csv")
    email = render_email_html(result, None)
    for text in ((tmp_path / "r.html").read_text(encoding="utf-8"),
                 (tmp_path / "r.csv").read_text(encoding="utf-8"),
                 email):
        assert "PARTNER-UNIT" not in text and "PARTNER-UID" not in text
        assert "REAL-UNIT" in text  # el cliente real sí aparece


def test_excluded_only_in_exclusiones_sheet(rules, tmp_path):
    """6,7,10: no en Detalle/Inventario; sí en hoja Exclusiones con sus datos."""
    units = [
        make_raw_unit(1, client_id=777, hours_ago=200, unit_name="PARTNER-UNIT", uid="PARTNER-UID"),
        make_raw_unit(2, client_id=10, hours_ago=200, unit_name="REAL-UNIT", uid="REAL-UID"),
    ]
    result = build_result(units, rules, exclusions=_by_id(777), device_lifecycle=_policy())
    out = tmp_path / "r.xlsx"
    generate_excel(result, out)
    wb = openpyxl.load_workbook(out)

    def sheet_text(name):
        return "\n".join(
            str(c.value) for row in wb[name].iter_rows() for c in row if c.value is not None
        )

    for name in ("Detalle Completo", "Inventario Hardware", "Casos Criticos"):
        assert "PARTNER-UNIT" not in sheet_text(name)
    excl = sheet_text("Exclusiones")
    assert "PARTNER-UNIT" in excl and "PARTNER-UID" in excl
    assert REASON in excl


def test_excluded_does_not_change_metrics(rules):
    """8,9,12: una flota partner grande no infla flota operativa ni % de servicio."""
    partner = [make_raw_unit(1000 + i, client_id=777, hours_ago=200) for i in range(100)]
    real = [make_raw_unit(1, hours_ago=1), make_raw_unit(2, hours_ago=200)]  # 1 op, 1 crítica
    result = build_result(partner + real, rules, exclusions=_by_id(777), device_lifecycle=_policy())
    assert result.evaluated_units == 2  # solo las reales
    assert result.total_excluded == 100
    assert result.overall_service_percent == 50.0  # 1 de 2 operando, partner no influye


def test_reconciliation_holds_with_exclusions(rules):
    """11: total = incluidas + excluidas + errores (sin errores aquí)."""
    units = [make_raw_unit(i, client_id=(777 if i < 5 else 10), hours_ago=100) for i in range(8)]
    result = build_result(units, rules, exclusions=_by_id(777), device_lifecycle=_policy())
    included = sum(1 for u in result.units if not u.is_excluded)
    assert result.total_units == included + result.total_excluded + len(result.errors)
