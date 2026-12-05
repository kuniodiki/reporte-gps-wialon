"""Normalización: de items crudos de Wialon a ``RawUnit`` con propietario.

Resuelve la relación usuario / creador / recurso / cuenta tal como lo hacía el
script legacy, pero de forma explícita y testeable, y registra los errores por
unidad en lugar de descartarlos en silencio.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from .logging_config import get_logger
from .models import ProcessingError, RawUnit

logger = get_logger("normalization")


# --------------------------------------------------------------------------- #
# Utilidades de tiempo / zona horaria
# --------------------------------------------------------------------------- #
def get_zoneinfo(tz_name: str) -> ZoneInfo:
    """Devuelve la zona horaria solicitada (requiere tzdata en Windows)."""
    return ZoneInfo(tz_name)


def utc_iso(ts: Optional[int]) -> Optional[str]:
    """Convierte un epoch UTC a texto ISO-8601 en UTC, o None."""
    if not ts or ts <= 0:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_str(ts: Optional[int], tz: ZoneInfo) -> Optional[str]:
    """Convierte un epoch UTC a texto legible en la zona horaria dada, o None."""
    if not ts or ts <= 0:
        return None
    return datetime.fromtimestamp(ts, tz=tz).strftime("%Y-%m-%d %H:%M")


# --------------------------------------------------------------------------- #
# Construcción de catálogos
# --------------------------------------------------------------------------- #
def build_resource_map(resources: list[dict[str, Any]]) -> dict[int, str]:
    """Mapa {id_recurso: nombre}."""
    return {r["id"]: r.get("nm", f"Recurso {r['id']}") for r in resources if "id" in r}


def build_device_type_map(hw_types: list[dict[str, Any]]) -> dict[int, str]:
    """Mapa {id_tipo_dispositivo: nombre legible} a partir del catálogo de Wialon.

    Se construye UNA sola vez por ejecución desde ``core/get_hw_types`` y se usa
    para resolver ``unit['hw']`` -> nombre de la columna "Device type" en memoria
    (sin llamadas por unidad). El nombre puede venir en ``name`` o ``nm``.
    """
    device_types: dict[int, str] = {}
    for item in hw_types:
        raw_id = item.get("id")
        if raw_id is None:
            continue
        try:
            type_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        name = item.get("name") or item.get("nm")
        if name:
            device_types[type_id] = str(name)
    return device_types


def resolve_device_type(
    unit: dict[str, Any], device_types_by_id: dict[int, str]
) -> tuple[Optional[int], str]:
    """Resuelve (device_type_id, device_type_name) de una unidad.

    Lee ``unit['hw']`` (ID interno del tipo de dispositivo) y lo busca en el
    catálogo. Si no hay ``hw`` o no está en el catálogo, el nombre es
    ``"DESCONOCIDO"`` y se conserva el id crudo para diagnóstico.
    """
    raw_hw = unit.get("hw")
    if raw_hw in (None, "", 0, "0"):
        return None, "DESCONOCIDO"
    try:
        type_id: Optional[int] = int(raw_hw)
    except (TypeError, ValueError):
        return None, "DESCONOCIDO"
    name = device_types_by_id.get(type_id, "DESCONOCIDO")
    return type_id, name


#: Marcador cuando ``crt`` no se puede resolver contra ``avl_resource``.
CLIENT_UNRESOLVED = "CLIENTE_NO_RESUELTO"


def resolve_owner(
    unit: dict[str, Any],
    resource_map: dict[int, str],
) -> dict[str, Any]:
    """Determina el CLIENTE/CUENTA operativo de una unidad (validado vs. Wialon real).

    El cliente/cuenta es ``unit['bact']`` resuelto contra ``avl_resource``
    (resource_map): en la cuenta real, ``bact`` coincide con un recurso en el 100 %
    de las unidades. ``crt`` es el **creador (usuario)**, NO un recurso; se conserva
    como ``creator_id`` (solo diagnóstico) y NUNCA se usa para identificar al cliente.

    Si ``bact`` falta o no tiene recurso: ``client_name = CLIENTE_NO_RESUELTO`` y se
    registra una advertencia, pero la unidad NO se descarta.
    """
    bact = unit.get("bact")
    crt = unit.get("crt")

    client_id = int(bact) if bact not in (None, "") else 0
    resolved = resource_map.get(client_id)
    if resolved is None:
        if bact in (None, ""):
            logger.warning("Unidad %r sin 'bact'; cliente no resuelto.", unit.get("id"))
        else:
            logger.warning(
                "Unidad %r: bact=%s sin recurso avl_resource correspondiente.",
                unit.get("id"),
                bact,
            )

    client_name = resolved or CLIENT_UNRESOLVED
    # En Wialon la "cuenta" de la unidad ES el recurso (bact); Cliente y Cuenta
    # apuntan al mismo recurso. crt (creador) es un usuario, no se resuelve aquí.
    account_name = resolved or ""
    creator_id = int(crt) if crt not in (None, "") else None

    return {
        "client_id": client_id,
        "client_name": client_name,
        "account_name": account_name,
        "creator_id": creator_id,
    }


def to_raw_units(
    units: list[dict[str, Any]],
    resource_map: dict[int, str],
    device_types_by_id: dict[int, str] | None = None,
) -> tuple[list[RawUnit], list[ProcessingError]]:
    """Convierte items de unidad a ``RawUnit``, recolectando errores parciales.

    Una unidad que no se pueda procesar (error IRRECUPERABLE, p. ej. sin ``id``)
    se registra en ``errors`` y NO se descarta en silencio. Un cliente no resuelto
    NO es un error irrecuperable: la unidad se conserva con ``CLIENTE_NO_RESUELTO``.

    Privacidad: del último mensaje (``lmsg``) se lee EXCLUSIVAMENTE el timestamp
    (``t``). Nunca se accede a ``lmsg['pos']`` (latitud/longitud), de modo que
    ninguna coordenada entra al modelo procesado.
    """
    device_types_by_id = device_types_by_id or {}
    raw_units: list[RawUnit] = []
    errors: list[ProcessingError] = []

    for unit in units:
        try:
            owner = resolve_owner(unit, resource_map)
            lmsg = unit.get("lmsg") or {}
            last_ts = lmsg.get("t", 0) or 0  # solo el timestamp; jamás la posición
            device_type_id, device_type_name = resolve_device_type(
                unit, device_types_by_id
            )
            raw_units.append(
                RawUnit(
                    unit_id=int(unit["id"]),
                    unit_name=unit.get("nm", "Sin Nombre"),
                    uid=str(unit.get("uid", "Sin UID")),
                    client_id=owner["client_id"],
                    client_name=owner["client_name"],
                    account_name=owner["account_name"],
                    creator_id=owner["creator_id"],
                    last_message_ts=int(last_ts) if last_ts else None,
                    device_type_id=device_type_id,
                    device_type_name=device_type_name,
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            errors.append(
                ProcessingError(
                    unit_id=unit.get("id"),
                    unit_name=unit.get("nm"),
                    error=f"Normalización: {exc}",
                )
            )
            logger.warning("No se pudo normalizar la unidad %r: %s", unit.get("id"), exc)

    return raw_units, errors
