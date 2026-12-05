"""Pruebas de clasificación y exclusiones."""

from __future__ import annotations

import pytest

from dumax_fleet_health.classification import check_exclusion, classify_status, process_units
from dumax_fleet_health.config import ExclusionEntry, Exclusions

from conftest import NOW_TS, TZ, make_raw_unit


@pytest.mark.parametrize(
    "hours, expected",
    [
        (0, "OPERANDO"),
        (23.9, "OPERANDO"),
        (24, "PREVENTIVO"),
        (47.9, "PREVENTIVO"),
        (48, "ATENCION"),
        (71.9, "ATENCION"),
        (72, "CRITICO"),
        (167.9, "CRITICO"),
        (168, "FUERA_DE_SERVICIO"),
        (1000, "FUERA_DE_SERVICIO"),
    ],
)
def test_classification_boundaries(rules, hours, expected):
    status, _ = classify_status(hours, rules)
    assert status == expected


def test_never_transmitted(rules):
    status, priority = classify_status(None, rules)
    assert status == "SIN_HISTORIAL"
    assert priority == rules.never_transmitted_priority


def test_exclusion_by_client(rules):
    exclusions = Exclusions(
        clients={"1001": ExclusionEntry("1001", "vetado", None, None)}
    )
    unit = make_raw_unit(1, client_id=1001)
    excluded, reason = check_exclusion(unit, exclusions)
    assert excluded is True
    assert "vetado" in reason


def test_exclusion_by_uid(rules):
    exclusions = Exclusions(
        unit_uids={"IMEI-123": ExclusionEntry("IMEI-123", "demo", None, None)}
    )
    unit = make_raw_unit(1, uid="IMEI-123")
    excluded, reason = check_exclusion(unit, exclusions)
    assert excluded is True
    assert "UID" in reason


def test_process_units_marks_excluded(rules):
    exclusions = Exclusions(
        clients={"10000001": ExclusionEntry("10000001", "Ejemplo", None, None)}
    )
    units = [
        make_raw_unit(1, client_id=1001, hours_ago=1),
        make_raw_unit(2, client_id=10000001, hours_ago=500),
    ]
    processed = process_units(
        units, rules, exclusions, now_ts=NOW_TS, tz=TZ, snapshot_date="2024-01-15"
    )
    by_id = {u.unit_id: u for u in processed}
    assert by_id[1].is_excluded is False
    assert by_id[2].is_excluded is True
