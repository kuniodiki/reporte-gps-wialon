"""Pruebas de comparación contra el historial y agregación."""

from __future__ import annotations

from dumax_fleet_health.history import PreviousState

from conftest import build_result, make_raw_unit


def _prev(status: str, priority: int, *, consecutive: int = 0, recovered: bool = False):
    return PreviousState(status, priority, consecutive, recovered)


def test_new_incident(rules):
    units = [make_raw_unit(1, hours_ago=30)]  # ahora PREVENTIVO
    prev = {1: _prev("OPERANDO", 0)}
    result = build_result(units, rules, previous_state=prev)
    unit = result.units[0]
    assert unit.is_new_incident is True
    assert result.total_new_incidents == 1


def test_recovery(rules):
    units = [make_raw_unit(1, hours_ago=1)]  # ahora OPERANDO
    prev = {1: _prev("CRITICO", 3, consecutive=4)}
    result = build_result(units, rules, previous_state=prev)
    unit = result.units[0]
    assert unit.is_recovered is True
    assert result.total_recovered == 1
    assert unit.consecutive_offline_days == 0


def test_escalation(rules):
    units = [make_raw_unit(1, hours_ago=100)]  # CRITICO (prioridad 3)
    prev = {1: _prev("PREVENTIVO", 1)}
    result = build_result(units, rules, previous_state=prev)
    assert result.units[0].is_escalated is True


def test_new_unit(rules):
    units = [make_raw_unit(99, hours_ago=1)]
    result = build_result(units, rules, previous_state={})
    assert result.units[0].is_new_unit is True


def test_missing_unit(rules):
    units = [make_raw_unit(1, hours_ago=1)]
    prev = {1: _prev("OPERANDO", 0), 777: _prev("CRITICO", 3)}
    result = build_result(units, rules, previous_state=prev)
    assert 777 in result.missing_unit_ids
    # La ausente NO se cuenta como offline en las métricas actuales.
    assert all(u.unit_id != 777 for u in result.units)


def test_reincidence(rules):
    units = [make_raw_unit(1, hours_ago=30)]  # vuelve a fallar
    prev = {1: _prev("OPERANDO", 0, recovered=True)}  # se había recuperado
    result = build_result(units, rules, previous_state=prev)
    assert result.units[0].is_recurrent is True


def test_consecutive_offline_days_increments(rules):
    units = [make_raw_unit(1, hours_ago=100)]
    prev = {1: _prev("CRITICO", 3, consecutive=2)}
    result = build_result(units, rules, previous_state=prev)
    assert result.units[0].consecutive_offline_days == 3


def test_service_percent(rules):
    units = [
        make_raw_unit(1, hours_ago=1),    # OPERANDO
        make_raw_unit(2, hours_ago=1),    # OPERANDO
        make_raw_unit(3, hours_ago=1),    # OPERANDO
        make_raw_unit(4, hours_ago=100),  # CRITICO
    ]
    result = build_result(units, rules)
    assert result.overall_service_percent == 75.0
