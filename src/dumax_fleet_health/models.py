"""Modelos de datos del dominio.

Se usan ``dataclasses`` por simplicidad y por no añadir dependencias pesadas:
el dominio es estable y no requiere validación en runtime de Pydantic.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Optional


@dataclass
class RawUnit:
    """Unidad cruda tal como llega de Wialon, ya con propietario resuelto.

    Separa la fase de extracción de la de clasificación.
    """

    unit_id: int
    unit_name: str
    uid: str
    # Cliente/cuenta operativo = unit["bact"] resuelto contra avl_resource (validado
    # vs. Wialon real). "CLIENTE_NO_RESUELTO" si bact no tiene recurso.
    client_id: int
    client_name: str
    # "Cuenta" apunta al mismo recurso (bact); en Wialon la cuenta de la unidad es
    # el recurso. creator_id = crt (creador/usuario), solo diagnóstico.
    account_name: str
    creator_id: Optional[int] = None
    # Epoch UTC en segundos del último mensaje; 0 o None = nunca transmitió.
    last_message_ts: Optional[int] = None
    # Tipo de dispositivo (hardware) resuelto desde el catálogo de Wialon.
    # device_type_id = unit["hw"] (ID interno); device_type_name = nombre legible
    # de la columna "Device type". "DESCONOCIDO" si no se pudo resolver.
    device_type_id: Optional[int] = None
    device_type_name: str = "DESCONOCIDO"


@dataclass
class ProcessedUnit:
    """Unidad ya clasificada y comparada contra el historial."""

    unit_id: int
    unit_name: str
    uid: str
    client_id: int  # = bact (recurso avl_resource)
    client_name: str  # recurso (avl_resource) resuelto desde bact
    account_name: str  # mismo recurso (bact); en Wialon la cuenta es el recurso

    last_message_utc: Optional[str]  # ISO-8601 en UTC, o None
    last_message_local: Optional[str]  # texto legible en hora local, o None
    offline_hours: Optional[float]  # horas desde la última transmisión, o None
    days_offline: Optional[int]

    status: str
    priority: int

    creator_id: Optional[int] = None  # = crt (creador/usuario), solo diagnóstico

    # --- Tipo de dispositivo y vigencia del hardware ---
    # Conectividad (status) y vigencia del hardware son dimensiones SEPARADAS.
    device_type_id: Optional[int] = None
    device_type_name: str = "DESCONOCIDO"
    device_lifecycle_status: str = "POR_REVISAR"
    device_recommended_action: str = "VALIDAR_MODELO"
    device_lifecycle_reason: str = ""

    is_excluded: bool = False
    exclusion_reason: Optional[str] = None

    snapshot_date: str = ""

    # Campos de comparación contra el snapshot anterior.
    previous_status: Optional[str] = None
    is_new_incident: bool = False
    is_recovered: bool = False
    is_escalated: bool = False
    is_recurrent: bool = False
    is_new_unit: bool = False
    consecutive_offline_days: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Representación serializable (para CSV / DataFrame)."""
        return asdict(self)


@dataclass
class ClientSummary:
    """Resumen agregado por cliente."""

    client_id: int
    client_name: str
    account_name: str
    total_units: int = 0
    operando: int = 0
    preventivo: int = 0
    atencion: int = 0
    critico: int = 0
    fuera_de_servicio: int = 0
    sin_historial: int = 0
    excluidas: int = 0
    nuevas_incidencias: int = 0
    recuperadas: int = 0

    @property
    def evaluated_units(self) -> int:
        """Unidades consideradas para el % de servicio (sin excluidas)."""
        return self.total_units - self.excluidas

    @property
    def service_percent(self) -> float:
        """Porcentaje de unidades OPERANDO sobre las evaluadas."""
        base = self.evaluated_units
        if base <= 0:
            return 0.0
        return round((self.operando / base) * 100, 2)


@dataclass
class ProcessingError:
    """Error parcial al procesar una unidad concreta (no aborta la corrida)."""

    unit_id: Optional[int]
    unit_name: Optional[str]
    error: str


@dataclass
class RunResult:
    """Resultado completo de una ejecución, listo para reportes y correo."""

    snapshot_date: str
    generated_at_local: str
    units: list[ProcessedUnit] = field(default_factory=list)
    client_summaries: list[ClientSummary] = field(default_factory=list)
    errors: list[ProcessingError] = field(default_factory=list)

    # Unidades que estaban antes y ya no devolvió Wialon (ausentes != offline).
    missing_unit_ids: list[int] = field(default_factory=list)

    service_target_percent: float = 95.0

    # --- Métricas agregadas globales (calculadas en build) ---
    total_units: int = 0
    total_excluded: int = 0
    total_operando: int = 0
    total_incidents: int = 0  # evaluadas y no OPERANDO
    total_new_incidents: int = 0
    total_recovered: int = 0
    total_critical: int = 0  # CRITICO + FUERA_DE_SERVICIO
    clients_below_target: int = 0

    @property
    def evaluated_units(self) -> int:
        return self.total_units - self.total_excluded

    @property
    def overall_service_percent(self) -> float:
        base = self.evaluated_units
        if base <= 0:
            return 0.0
        return round((self.total_operando / base) * 100, 2)
