"""Simulador de máquinas con continuidad en el tiempo, según las reglas de generación de AI4I 2020.

A diferencia de Ai4iSimulator (que reproduce filas independientes del dataset), aquí cada lectura
depende de la anterior: las temperaturas derivan poco a poco, el desgaste se acumula mientras la
máquina trabaja y vuelve a 0 al cambiar la herramienta.

Implementa dos puertos: SensorReader (leer la máquina) y MachineActuator (darle órdenes). Cada
llamada a read() avanza un latido la simulación de esa máquina.
"""

import math
import random
from collections.abc import Mapping
from dataclasses import dataclass

from maintenance.domain.reading import MachineReading

# Desgaste que suma cada ciclo de proceso según el tipo de producto (regla publicada de AI4I)
WEAR_PER_CYCLE_MIN = {"L": 2.0, "M": 3.0, "H": 5.0}

# Potencia nominal calibrada con las medias del dataset (par ~40 Nm, ~1540 rpm → ~6,4 kW).
# La ficha de AI4I habla de 2860 W, pero no cuadra con sus propios datos: el modelo aprendió
# de los datos, así que calibramos con ellos.
NOMINAL_POWER_W = 6400.0
RPM_RANGE = (1168.0, 2886.0)  # Mínimo y máximo de velocidad en el dataset

AIR_MEAN_K = 300.0
PROCESS_DELTA_K = 10.0  # Temperatura de proceso = aire + 10 K + deriva propia
TORQUE_MEAN_NM = 40.0


@dataclass
class _PlantMachine:
    """Estado físico de una máquina simulada."""

    product_type: str
    running: bool = False  # Detenida hasta que el servicio diga lo contrario
    air_k: float = AIR_MEAN_K
    process_drift_k: float = 0.0
    torque_nm: float = TORQUE_MEAN_NM
    tool_wear_min: float = 0.0


class TimeSeriesSimulator:
    """Implementa SensorReader y MachineActuator sobre máquinas simuladas."""

    def __init__(
        self,
        machine_types: Mapping[str, str],
        *,
        speed: float = 1.0,
        rng: random.Random | None = None,
    ) -> None:
        """Crea una máquina simulada por cada id.

        Args:
            machine_types: id de cada máquina → tipo de producto ("L", "M" o "H").
            speed: ciclos de proceso por latido (1.0 = un ciclo completo en cada lectura).
            rng: generador aleatorio; con una semilla fija, la simulación es reproducible.
        """
        self._machines = {
            machine_id: _PlantMachine(product_type)
            for machine_id, product_type in machine_types.items()
        }
        self._speed = speed
        self._rng = rng or random.Random()

    # --- SensorReader --------------------------------------------------------------

    def read(self, machine_id: str) -> MachineReading:
        """Avanza un latido la máquina indicada y devuelve su lectura."""
        machine = self._machines[machine_id]
        self._step(machine)

        if machine.running:
            rpm = self._rpm_for(machine.torque_nm)
            torque = machine.torque_nm
        else:
            rpm, torque = 0.0, 0.0

        return MachineReading(
            air_temperature_k=round(machine.air_k, 1),
            process_temperature_k=round(
                machine.air_k + PROCESS_DELTA_K + machine.process_drift_k, 1
            ),
            rotational_speed_rpm=round(rpm),
            torque_nm=round(torque, 1),
            tool_wear_min=round(machine.tool_wear_min, 1),
        )

    # --- MachineActuator -----------------------------------------------------------

    def set_running(self, machine_id: str, running: bool) -> None:
        """Pone en marcha o detiene la máquina simulada."""
        self._machines[machine_id].running = running

    def replace_tool(self, machine_id: str) -> None:
        """Herramienta nueva: el desgaste vuelve a 0."""
        self._machines[machine_id].tool_wear_min = 0.0

    # --- Física ----------------------------------------------------------------------

    def _step(self, machine: _PlantMachine) -> None:
        # Paseos aleatorios con vuelta a la media: derivan poco a poco, pero no se escapan.
        # Desviaciones estacionarias de AI4I: 2 K el aire y 1 K la deriva del proceso.
        machine.air_k = self._mean_reverting(machine.air_k, AIR_MEAN_K, 0.01, 2.0)
        machine.process_drift_k = self._mean_reverting(machine.process_drift_k, 0.0, 0.01, 1.0)

        if not machine.running:
            return  # Parada: ni hace par ni gasta herramienta

        # El par cambia más deprisa (cada ciclo es una pieza distinta), nunca negativo
        torque = self._mean_reverting(machine.torque_nm, TORQUE_MEAN_NM, 0.2, 10.0)
        machine.torque_nm = max(torque, 0.0)
        machine.tool_wear_min += WEAR_PER_CYCLE_MIN[machine.product_type] * self._speed

    def _mean_reverting(
        self, value: float, mean: float, theta: float, stationary_std: float
    ) -> float:
        """Un paso de un proceso AR(1): vuelve hacia la media con fuerza theta."""
        # Ruido calibrado para que, a la larga, la desviación típica sea stationary_std
        noise_std = stationary_std * math.sqrt(1 - (1 - theta) ** 2)
        return value + theta * (mean - value) + self._rng.gauss(0.0, noise_std)

    def _rpm_for(self, torque_nm: float) -> float:
        # Potencia constante: a más par, menos velocidad (P = par · ω). En los extremos de par,
        # la velocidad satura y la potencia se sale de rango: así aparecen los fallos PWF.
        omega_rad_s = NOMINAL_POWER_W / max(torque_nm, 1.0)
        rpm = omega_rad_s * 60 / (2 * math.pi) + self._rng.gauss(0.0, 50.0)
        return min(max(rpm, RPM_RANGE[0]), RPM_RANGE[1])
