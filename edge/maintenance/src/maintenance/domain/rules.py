"""Reglas de mantenimiento: condiciones sobre una lectura que piden una acción al operador.

Python puro. Cada regla solo dice si su condición se cumple y qué alerta corresponde: no guarda
estado. Cuándo avisar (una vez al activarse) lo decide el servicio, igual para todas las reglas.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from maintenance.domain.reading import MachineReading


@dataclass(frozen=True)
class RuleAlert:
    """Alerta que pide una regla, con los campos comunes del contrato MQTT."""

    kind: str
    category: str
    severity: str
    message: str
    details: Mapping[str, float] = field(default_factory=dict)


class MaintenanceRule(Protocol):
    """Condición de mantenimiento sobre una lectura (patrón Strategy).

    Las implementaciones deben ser inmutables y comparables (por ejemplo, dataclass congelada):
    el servicio las usa como clave para recordar qué reglas están activas en cada máquina.
    """

    def is_active(self, reading: MachineReading) -> bool:
        """Indica si la condición de la regla se cumple con esta lectura."""
        ...

    def alert(self, reading: MachineReading) -> RuleAlert:
        """Alerta que corresponde a esta lectura cuando la regla está activa."""
        ...


@dataclass(frozen=True)
class ToolWearRule:
    """Mantenimiento preventivo: herramienta desgastada → sustituirla antes de que falle.

    En AI4I, la herramienta falla (TWF) con un desgaste aleatorio entre 200 y 240 min. El modelo
    no puede predecirlo (no hay señal en las variables), así que se cubre con esta regla.
    """

    threshold_min: float = 200.0

    def is_active(self, reading: MachineReading) -> bool:
        """Activa cuando el desgaste alcanza el umbral."""
        return reading.tool_wear_min >= self.threshold_min

    def alert(self, reading: MachineReading) -> RuleAlert:
        """Aviso de sustitución, con el desgaste actual y el límite."""
        return RuleAlert(
            kind="sustituir_herramienta",
            category="mantenimiento_preventivo",
            severity="media",
            message=f"Herramienta con {reading.tool_wear_min:.0f} min de "
            f"desgaste: sustituirla (límite {self.threshold_min:.0f} min)",
            details={
                "desgaste_herramienta_min": reading.tool_wear_min,
                "limite_min": self.threshold_min,
            },
        )
