"""Pruebas de resolución del cliente/cuenta (contrato validado contra Wialon real).

Validado en la cuenta real: ``bact`` coincide con un recurso (`avl_resource`) en el
100 % de las unidades; ``crt`` (creador/usuario) en el 0 %. Por tanto el cliente se
resuelve con ``bact``; ``crt`` se conserva como `creator_id` (solo diagnóstico) y
NUNCA identifica al cliente.
"""

from __future__ import annotations

from dumax_fleet_health.normalization import (
    CLIENT_UNRESOLVED,
    build_resource_map,
    resolve_owner,
    to_raw_units,
)

# 5001 es un recurso (posible bact); 8001 NO es recurso (es un crt/usuario).
RESOURCES = build_resource_map(
    [
        {"id": 5001, "nm": "Transportes Alfa"},
    ]
)


def test_client_resolved_from_bact():
    """bact se usa como client_id y se resuelve su nombre contra avl_resource."""
    owner = resolve_owner({"id": 1, "crt": 8001, "bact": 5001}, RESOURCES)
    assert owner["client_id"] == 5001
    assert owner["client_name"] == "Transportes Alfa"
    assert owner["account_name"] == "Transportes Alfa"  # cuenta = mismo recurso
    assert owner["creator_id"] == 8001  # crt solo diagnóstico


def test_crt_is_not_used_as_client():
    """crt (creador/usuario) NO identifica al cliente aunque exista."""
    # bact ausente, crt presente: el cliente NO debe resolverse desde crt.
    owner = resolve_owner({"id": 1, "crt": 8001}, RESOURCES)
    assert owner["client_name"] == CLIENT_UNRESOLVED
    assert owner["client_id"] != 8001
    assert owner["creator_id"] == 8001


def test_bact_without_matching_resource():
    """bact presente pero sin recurso -> CLIENTE_NO_RESUELTO (client_id conservado)."""
    owner = resolve_owner({"id": 1, "crt": 8001, "bact": 9999}, RESOURCES)
    assert owner["client_id"] == 9999
    assert owner["client_name"] == CLIENT_UNRESOLVED


def test_missing_bact():
    """Ausencia de bact -> CLIENTE_NO_RESUELTO, sin reventar."""
    owner = resolve_owner({"id": 1, "crt": 8001}, RESOURCES)
    assert owner["client_name"] == CLIENT_UNRESOLVED
    assert owner["client_id"] == 0


def test_unresolved_client_unit_is_not_dropped():
    """Una unidad con cliente no resuelto sigue presente (no se descarta)."""
    units = [
        {"id": 1, "nm": "OK", "uid": "U1", "hw": 1, "crt": 8001, "bact": 5001},
        {"id": 2, "nm": "ND", "uid": "U2", "hw": 1, "crt": 8001, "bact": 9999},
    ]
    raw, errors = to_raw_units(units, RESOURCES, {1: "Ruptela Eco5"})
    assert not errors
    assert len(raw) == 2  # la no resuelta NO desaparece
    nd = next(r for r in raw if r.unit_id == 2)
    assert nd.client_name == CLIENT_UNRESOLVED
