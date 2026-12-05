"""Cliente HTTP para la API de Wialon (solo lectura).

Responsabilidades:
- Login con token, conservar ``sid`` en memoria y cerrar sesión siempre.
- Consultar recursos, usuarios y unidades con los flags mínimos necesarios.
- Reintentos limitados ante fallas transitorias, timeouts y validación de
  respuestas (HTTP + errores propios de Wialon).
- No imprimir nunca el token ni el ``sid``.

No realiza ninguna operación de escritura sobre Wialon.
"""

from __future__ import annotations

import json
import time
from types import TracebackType
from typing import Any, Optional

import requests

from .logging_config import get_logger

logger = get_logger("wialon_client")

# Flags Wialon (bitmask de core/search_items, formato de datos de cada item).
# Recursos: 1 (base, incluye nm) -> resource_map para resolver el cliente (crt).
_FLAGS_RESOURCE = 1
# Unidades (combinación VALIDADA contra la cuenta real de DUMAX):
#   0x0001 (1)    general: id, nm, uid
#   0x0004 (4)    billing: crt (creador/usuario) y bact (cuenta/recurso)
#   0x0100 (256)  propiedades avanzadas: incluye hw (tipo de dispositivo)
#   0x0400 (1024) lastMessage: lmsg (incluye t = última transmisión)
# = 1285. El bit billing (4) es IMPRESCINDIBLE: con 1281 el payload real NO trae
# crt/bact (verificado: 0/6226 unidades). El cliente/cuenta operativo se resuelve
# con bact contra avl_resource (bact ∈ avl_resource en 6226/6226); crt es el
# creador (usuario), NO un recurso (crt ∈ avl_resource en 0/6226). La posición
# viaja en lmsg.pos (y en pos de nivel superior) y se descarta en la normalización
# (solo se lee lmsg.t). Pendiente (NO incluido): estado de conexión = 2097152,
# campos personalizados = 8, perfil = 8388608.
_FLAGS_UNIT = 1 | 4 | 256 | 1024  # 1285

# Códigos de error de Wialon que NO tiene sentido reintentar.
_NON_RETRIABLE_WIALON_ERRORS = {
    1,  # Invalid session
    4,  # Invalid input / unknown error type
    5,  # Error performing request
    7,  # Access denied
    8,  # Invalid user name or password
    1003,  # Only one request allowed (login)
}


class WialonError(Exception):
    """Error devuelto por la API de Wialon o fallo de comunicación."""


class WialonClient:
    """Cliente mínimo de solo lectura para Wialon.

    Úsese como context manager para garantizar el cierre de sesión::

        with WialonClient(token, host) as client:
            units = client.search_units()
    """

    def __init__(
        self,
        token: str,
        host: str,
        *,
        timeout: int = 60,
        max_retries: int = 3,
        backoff_seconds: float = 2.0,
    ) -> None:
        if not token:
            raise WialonError("Se requiere un token de Wialon no vacío.")
        self._token = token
        self._host = host
        self._timeout = timeout
        self._max_retries = max_retries
        self._backoff = backoff_seconds
        self._sid: Optional[str] = None
        self._session = requests.Session()

    # -- Context manager -------------------------------------------------- #
    def __enter__(self) -> "WialonClient":
        self.login()
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        self.logout()
        self._session.close()

    # -- Llamada de bajo nivel ------------------------------------------- #
    def _call(self, svc: str, params: dict[str, Any], *, with_sid: bool = True) -> Any:
        """Ejecuta una llamada a Wialon con reintentos y validación.

        Nunca registra el token ni el ``sid``.
        """
        payload: dict[str, str] = {"svc": svc, "params": json.dumps(params)}
        if with_sid:
            if not self._sid:
                raise WialonError(f"Llamada a '{svc}' sin sesión activa (sid faltante).")
            payload["sid"] = self._sid

        last_error: Optional[str] = None
        for attempt in range(1, self._max_retries + 1):
            try:
                response = self._session.post(
                    self._host, data=payload, timeout=self._timeout
                )
            except requests.Timeout:
                last_error = f"timeout tras {self._timeout}s"
                logger.warning("'%s' intento %d/%d: %s", svc, attempt, self._max_retries, last_error)
                self._sleep_backoff(attempt)
                continue
            except requests.RequestException as exc:
                last_error = f"error de red: {exc}"
                logger.warning("'%s' intento %d/%d: %s", svc, attempt, self._max_retries, last_error)
                self._sleep_backoff(attempt)
                continue

            if response.status_code != 200:
                last_error = f"HTTP {response.status_code}"
                logger.warning("'%s' intento %d/%d: %s", svc, attempt, self._max_retries, last_error)
                # 5xx puede ser transitorio; 4xx normalmente no.
                if 500 <= response.status_code < 600:
                    self._sleep_backoff(attempt)
                    continue
                raise WialonError(f"'{svc}' devolvió {last_error}")

            try:
                data = response.json()
            except json.JSONDecodeError as exc:
                last_error = f"respuesta no es JSON válido: {exc}"
                logger.warning("'%s' intento %d/%d: %s", svc, attempt, self._max_retries, last_error)
                self._sleep_backoff(attempt)
                continue

            # Wialon devuelve {"error": N} ante fallo.
            if isinstance(data, dict) and "error" in data and data["error"] != 0:
                code = data["error"]
                reason = data.get("reason", "")
                if code in _NON_RETRIABLE_WIALON_ERRORS:
                    raise WialonError(f"'{svc}' error Wialon {code} {reason}".strip())
                last_error = f"error Wialon {code} {reason}".strip()
                logger.warning("'%s' intento %d/%d: %s", svc, attempt, self._max_retries, last_error)
                self._sleep_backoff(attempt)
                continue

            return data

        raise WialonError(f"'{svc}' falló tras {self._max_retries} intentos: {last_error}")

    def _sleep_backoff(self, attempt: int) -> None:
        """Espera exponencial entre reintentos (no espera tras el último)."""
        if attempt < self._max_retries:
            time.sleep(self._backoff * attempt)

    # -- Sesión ----------------------------------------------------------- #
    def login(self) -> None:
        """Inicia sesión y conserva el ``sid`` en memoria."""
        logger.info("Iniciando sesión en Wialon...")
        data = self._call("token/login", {"token": self._token}, with_sid=False)
        sid = data.get("eid") if isinstance(data, dict) else None
        if not sid:
            raise WialonError("Login sin 'eid' en la respuesta.")
        self._sid = sid
        logger.info("Sesión iniciada correctamente.")

    def logout(self) -> None:
        """Cierra la sesión si está activa. No propaga errores."""
        if not self._sid:
            return
        try:
            self._call("core/logout", {})
            logger.info("Sesión cerrada.")
        except WialonError as exc:
            logger.warning("No se pudo cerrar la sesión limpiamente: %s", exc)
        finally:
            self._sid = None

    # -- Consultas de catálogo ------------------------------------------- #
    @staticmethod
    def _search_spec(items_type: str, flags: int) -> dict[str, Any]:
        return {
            "spec": {
                "itemsType": items_type,
                "propName": "sys_name",
                "propValueMask": "*",
                "sortType": "sys_name",
            },
            "force": 1,
            "flags": flags,
            "from": 0,
            "to": 0,
        }

    def _search_items(self, items_type: str, flags: int) -> list[dict[str, Any]]:
        data = self._call("core/search_items", self._search_spec(items_type, flags))
        if not isinstance(data, dict) or "items" not in data:
            raise WialonError(f"Respuesta inesperada al buscar '{items_type}'.")
        items = data.get("items") or []
        logger.info("Wialon devolvió %d '%s'.", len(items), items_type)
        return items

    def search_resources(self) -> list[dict[str, Any]]:
        """Devuelve los recursos (avl_resource); base para resolver el cliente (crt)."""
        return self._search_items("avl_resource", _FLAGS_RESOURCE)

    def search_units(self) -> list[dict[str, Any]]:
        """Devuelve las unidades (avl_unit) con su último mensaje."""
        return self._search_items("avl_unit", _FLAGS_UNIT)

    def get_hw_types(self) -> list[dict[str, Any]]:
        """Devuelve el catálogo de tipos de dispositivo (hardware) de Wialon.

        Una SOLA llamada por ejecución (``core/get_hw_types``) trae todo el
        catálogo; el nombre de cada unidad se resuelve luego en memoria contra
        ``unit['hw']``. NO se hace una llamada por unidad.

        El resultado es una lista de ``{"id": <int>, "name": "<str>", ...}``,
        donde ``name`` coincide con la columna "Device type" del administrador.
        """
        # Wialon Technical Care confirmó que la llamada correcta usa params={}
        # (sin filterType/filterValue/ignorelicense). El catálogo completo se
        # devuelve como lista.
        data = self._call("core/get_hw_types", {})
        # Algunas versiones envuelven la lista en un dict; toleramos ambos.
        if isinstance(data, dict):
            data = data.get("items") or data.get("types") or []
        if not isinstance(data, list):
            raise WialonError("Respuesta inesperada de core/get_hw_types.")
        logger.info("Wialon devolvió %d tipos de dispositivo.", len(data))
        return data
