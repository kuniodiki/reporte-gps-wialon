"""Datos de ejemplo para correr en modo MOCK (sin token real).

Genera items con la misma forma que devuelve Wialon, alineados con el contrato
validado contra la cuenta real: el cliente/cuenta es ``unit['bact']`` resuelto
contra ``avl_resource``; ``crt`` es el creador (usuario), solo diagnóstico. Cubre
todos los estados operativos, una unidad que nunca transmitió, un cliente excluido,
los cuatro estados de vigencia de hardware, un tipo de dispositivo desconocido y un
cliente NO resuelto (``bact`` sin recurso).

Las posiciones (``lmsg.pos``) se incluyen a propósito para verificar que la
normalización las descarta: ninguna coordenada debe llegar al modelo ni a los
reportes.
"""

from __future__ import annotations

from typing import Any

H = 3600  # segundos por hora

# Coordenada ficticia incrustada en el último mensaje para probar que NUNCA
# se propaga a los reportes (ver pruebas de privacidad).
_FAKE_POS = {"y": 19.4326, "x": -99.1332, "s": 0, "c": 0}

# IDs de recurso (avl_resource). El CLIENTE/CUENTA es 'bact' y coincide con uno.
RES_ALFA = 5001          # cliente/cuenta (bact)
RES_BETA = 5002          # cliente/cuenta (bact)
RES_PARTNER = 10000001  # cliente excluido (coincide con exclusiones.example.yml)
BACT_SIN_RECURSO = 9999  # bact sin avl_resource -> CLIENTE_NO_RESUELTO
# 'crt' es el creador (usuario), NO un recurso: estos ids no están en resources().
CRT_USER_A = 8001
CRT_USER_B = 8002
CRT_USER_C = 8003

# IDs de tipo de dispositivo (hw) usados en el mock.
HW_RUPTELA_ECO5 = 1
HW_QUECLINK_GV300 = 2
HW_EJEMPLO_VIGENTE = 3      # coincide con la clave del *.example.yml -> VIGENTE
HW_EJEMPLO_OBSOLETO = 4     # coincide con la clave del *.example.yml -> OBSOLETO
HW_DESCONOCIDO = 999        # no existe en el catálogo -> DESCONOCIDO


def hw_types() -> list[dict[str, Any]]:
    """Catálogo de tipos de dispositivo, como ``core/get_hw_types`` (params={}).

    Nota: ``HW_DESCONOCIDO`` NO se incluye a propósito para forzar un tipo
    "DESCONOCIDO" en la resolución.
    """
    return [
        {"id": HW_RUPTELA_ECO5, "name": "Ruptela Eco5", "tp": "ruptela"},
        {"id": HW_QUECLINK_GV300, "name": "Queclink GV300", "tp": "queclink"},
        {"id": HW_EJEMPLO_VIGENTE, "name": "TIPO DE DISPOSITIVO DE EJEMPLO", "tp": "demo"},
        {"id": HW_EJEMPLO_OBSOLETO, "name": "TIPO ANTIGUO DE EJEMPLO", "tp": "demo"},
    ]


def resources() -> list[dict[str, Any]]:
    """Recursos avl_resource: el cliente/cuenta de cada unidad es su ``bact``."""
    return [
        {"id": RES_ALFA, "nm": "Transportes Alfa"},
        {"id": RES_BETA, "nm": "Beta Logistica"},
        {"id": RES_PARTNER, "nm": "Partner Ejemplo"},
    ]


def units(now_ts: int) -> list[dict[str, Any]]:
    """Unidades de ejemplo con tiempos relativos a ``now_ts``.

    ``bact`` = cliente/cuenta (avl_resource); ``crt`` = creador (usuario, diagnóstico).
    """

    def lmsg(hours_ago: float | None) -> dict[str, Any]:
        if hours_ago is None:
            return {}
        # Incluye 'pos' (coordenadas) a propósito: la normalización debe ignorarla.
        return {"lmsg": {"t": int(now_ts - hours_ago * H), "pos": dict(_FAKE_POS)}}

    return [
        # Cliente Alfa (bact=RES_ALFA)
        {"id": 9001, "nm": "ALFA-01", "uid": "111000111", "hw": HW_RUPTELA_ECO5,
         "crt": CRT_USER_A, "bact": RES_ALFA, **lmsg(1)},
        {"id": 9002, "nm": "ALFA-02", "uid": "111000222", "hw": HW_EJEMPLO_VIGENTE,
         "crt": CRT_USER_A, "bact": RES_ALFA, **lmsg(30)},
        {"id": 9003, "nm": "ALFA-03", "uid": "111000333", "hw": HW_EJEMPLO_OBSOLETO,
         "crt": CRT_USER_A, "bact": RES_ALFA, **lmsg(100)},
        {"id": 9004, "nm": "ALFA-04", "uid": "111000444", "hw": HW_QUECLINK_GV300,
         "crt": CRT_USER_A, "bact": RES_ALFA, **lmsg(None)},
        # Cliente Beta (bact=RES_BETA)
        {"id": 9101, "nm": "BETA-01", "uid": "222000111", "hw": HW_QUECLINK_GV300,
         "crt": CRT_USER_B, "bact": RES_BETA, **lmsg(2)},
        {"id": 9102, "nm": "BETA-02", "uid": "222000222", "hw": HW_DESCONOCIDO,
         "crt": CRT_USER_B, "bact": RES_BETA, **lmsg(200)},
        {"id": 9103, "nm": "BETA-03", "uid": "222000333", "hw": HW_RUPTELA_ECO5,
         "crt": CRT_USER_B, "bact": RES_BETA, **lmsg(60)},
        # Cliente excluido: Partner Ejemplo (bact=RES_PARTNER)
        {"id": 9201, "nm": "ARM-01", "uid": "333000111", "hw": HW_RUPTELA_ECO5,
         "crt": CRT_USER_C, "bact": RES_PARTNER, **lmsg(500)},
        # Cliente NO resuelto: bact sin recurso correspondiente (no debe desaparecer).
        {"id": 9301, "nm": "ND-01", "uid": "444000111", "hw": HW_RUPTELA_ECO5,
         "crt": CRT_USER_A, "bact": BACT_SIN_RECURSO, **lmsg(5)},
    ]
