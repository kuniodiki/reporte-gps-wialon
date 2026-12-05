"""Pruebas de persistencia de snapshots e historial."""

from __future__ import annotations

from dumax_fleet_health.history import (
    find_previous_snapshot,
    load_previous_state,
    save_snapshot,
)

from conftest import build_result, make_raw_unit


def test_snapshot_roundtrip_and_previous(rules, tmp_path):
    # Día 1: una unidad offline.
    day1 = build_result([make_raw_unit(1, hours_ago=100)], rules)
    for u in day1.units:
        u.snapshot_date = "2024-01-14"
    save_snapshot(day1.units, tmp_path, "2024-01-14")

    # Al correr el día 2, el "anterior" debe ser el del día 1.
    prev = load_previous_state(tmp_path, "2024-01-15")
    assert 1 in prev
    assert prev[1].status == "CRITICO"

    # No existe snapshot anterior a 2024-01-14.
    assert find_previous_snapshot(tmp_path, "2024-01-14") is None
