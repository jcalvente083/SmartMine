"""Servicio del nodo de Mantenimiento: aplica comandos a las máquinas y publica telemetría.

Orquesta el dominio (Machine) a través de puertos: no sabe nada de MQTT, ficheros, CSV
ni del modelo de ML que hay detrás del predictor.
"""

import logging
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from typing import ClassVar

from maintenance.domain.machine import (
    CommandOutcome,
    CommandResult,
    Machine,
    MachineState,
)
from maintenance.domain.prediction import FailurePrediction
from maintenance.domain.reading import MachineReading
from maintenance.domain.rules import MaintenanceRule, RuleAlert
from maintenance.ports import (
    FailurePredictor,
    LockoutStore,
    LockoutStoreError,
    MachineActuator,
    SensorReader,
)
from smartmine_common.ports import EventPublisher

logger = logging.getLogger(__name__)

type MachineAction = Callable[[Machine], CommandResult]


class MaintenanceService:
    """Orquesta las máquinas: comandos, emergencia, candados LOTO, actuador y alertas de fallo."""

    _MACHINE_COMMANDS: ClassVar[Mapping[str, MachineAction]] = {
        "start": Machine.start,
        "stop": Machine.stop,
    }
    # Comandos de candado: además de ejecutarse, cambian lo que hay que persistir
    _LOCKOUT_COMMANDS: ClassVar[Mapping[str, MachineAction]] = {
        "iniciar_mantenimiento": Machine.start_maintenance,
        "finalizar_mantenimiento": Machine.end_maintenance,
    }
    _EMERGENCY_COMMANDS: ClassVar[Mapping[str, MachineAction]] = {
        "estop": Machine.emergency_stop,
        "reset": Machine.reset,
    }

    def __init__(
        self,
        machines: Mapping[str, str],
        sensors: SensorReader,
        actuator: MachineActuator,
        predictor: FailurePredictor,
        publisher: EventPublisher,
        lockout_store: LockoutStore,
        *,
        clock: Callable[[], float] = time.monotonic,
        alert_cooldown_s: float = 30.0,
        risk_clear_probability: float = 0.5,
        rules: Sequence[MaintenanceRule] = (),
    ) -> None:
        """Crea el servicio.

        Args:
            machines: id de cada máquina → tipo de producto que procesa ("L", "M" o "H").
            clock: reloj para el periodo de silencio de las alertas (inyectable en pruebas).
            alert_cooldown_s: segundos mínimos entre dos alertas de riesgo de una misma máquina.
            risk_clear_probability: por debajo de esta probabilidad, un episodio de riesgo se da
                por terminado (histéresis: entra con el umbral del modelo, sale con este valor).
            rules: reglas de mantenimiento que se evalúan en cada latido.
        """
        self._product_types = dict(machines)
        self._sensors = sensors
        self._actuator = actuator
        self._predictor = predictor
        self._publisher = publisher
        self._lockout_store = lockout_store
        self._clock = clock
        self._alert_cooldown_s = alert_cooldown_s
        self._last_alert_at: dict[str, float] = {}  # Hora de la última alerta de cada máquina
        self._risk_clear_probability = risk_clear_probability
        self._at_risk: set[str] = set()  # Máquinas con un episodio de riesgo en curso
        self._rules = tuple(rules)
        self._active_rules: set[tuple[str, MaintenanceRule]] = set()  # (máquina, regla) ya avisadas
        # Al final: necesita el almacén ya asignado para restaurar los candados
        self._machines = self._build_machines(machines)
        # Al arrancar, cada máquina física tiene que quedar como dice el dominio
        # (por ejemplo, una con candado restaurado debe estar detenida)
        for machine in self._machines.values():
            self._sync_actuator(machine)

    def state_of(self, machine_id: str) -> MachineState:
        """Estado de operación actual de una máquina."""
        return self._machines[machine_id].state

    def is_locked_out(self, machine_id: str) -> bool:
        """Indica si la máquina tiene puesto el candado LOTO."""
        return self._machines[machine_id].locked_out

    def tick(self) -> None:
        """Publica la telemetría de todas las máquinas y avisa si alguna corre riesgo."""
        for machine in self._machines.values():
            reading = self._sensors.read(machine.machine_id)

            # Solo se predice en marcha: parada, la velocidad y el par valen 0, valores que
            # el modelo nunca vio al entrenar
            prediction = None
            if machine.state == MachineState.OPERATING:
                prediction = self._predict(machine.machine_id, reading)
            else:
                reading = replace(reading, rotational_speed_rpm=0, torque_nm=0)
                # Parada, el episodio de riesgo termina: si vuelve a arrancar en riesgo, se avisa
                self._at_risk.discard(machine.machine_id)

            telemetry = {
                "temperatura_aire_k": reading.air_temperature_k,
                "temperatura_proceso_k": reading.process_temperature_k,
                "velocidad_rpm": reading.rotational_speed_rpm,
                "torque_nm": reading.torque_nm,
                "desgaste_herramienta_min": reading.tool_wear_min,
                "modo_operacion": machine.state,
                # Entero y no bool: el parser JSON de Telegraf descarta los booleanos
                "bloqueo_loto": int(machine.locked_out),
            }
            if prediction is not None:
                telemetry["probabilidad_fallo"] = round(prediction.probability, 4)
            self._publisher.publish_telemetry(machine.machine_id, telemetry)

            if prediction is not None:
                self._alert_if_needed(machine.machine_id, prediction)
            self._evaluate_rules(machine.machine_id, reading)

    def handle_command(self, machine_id: str, command_id: str, command: str) -> None:
        """Aplica un comando a una máquina y responde siempre con un ACK."""
        machine = self._machines.get(machine_id)
        if machine is None:
            self._reject(machine_id, command_id, f"Máquina desconocida: {machine_id}")
            return

        # Va aparte: no cambia la marcha de la máquina, sino su herramienta
        if command == "sustituir_herramienta":
            result = machine.replace_tool()
            if result.outcome == CommandOutcome.EXECUTED:
                self._actuator.replace_tool(machine_id)
            self._respond(machine_id, command_id, result)
            return

        lockout_action = self._LOCKOUT_COMMANDS.get(command)
        if lockout_action is not None:
            self._respond(machine_id, command_id, self._apply_lockout(machine, lockout_action))
            return

        action = self._MACHINE_COMMANDS.get(command)
        if action is None:
            self._reject(machine_id, command_id, f"Comando desconocido: {command}")
            return

        self._respond(machine_id, command_id, self._execute(machine, action))

    def handle_emergency(self, command_id: str, command: str) -> None:
        """Aplica un comando de emergencia global a todas las máquinas."""
        action = self._EMERGENCY_COMMANDS.get(command)
        if action is None:
            return  # No es un comando de emergencia: se ignora

        for machine in self._machines.values():
            self._respond(machine.machine_id, command_id, self._execute(machine, action))

    def _execute(self, machine: Machine, action: MachineAction) -> CommandResult:
        """Aplica un comando del dominio y, si se ejecuta, lo traslada a la máquina física."""
        result = action(machine)
        if result.outcome == CommandOutcome.EXECUTED:
            self._sync_actuator(machine)
        return result

    def _sync_actuator(self, machine: Machine) -> None:
        """Pone la máquina física en marcha o parada según el estado del dominio.

        Una sola regla para start, stop, estop y reset. Repetir una orden que ya estaba
        (detener una máquina detenida) no cambia nada.
        """
        self._actuator.set_running(machine.machine_id, machine.state == MachineState.OPERATING)

    def _predict(self, machine_id: str, reading: MachineReading) -> FailurePrediction | None:
        """Predice con el tipo de producto de la máquina. Si el modelo falla, devuelve None."""
        try:
            return self._predictor.predict(reading, self._product_types[machine_id])
        except Exception:
            # Captura amplia a propósito: la predicción es un aviso, no una función de
            # seguridad. Un fallo del modelo no puede detener la telemetría, los comandos
            # ni la emergencia.
            logger.exception("Error al predecir el fallo de %s", machine_id)
            return None

    def _alert_if_needed(self, machine_id: str, prediction: FailurePrediction) -> None:
        """Publica una alerta al empezar un episodio de riesgo, no en cada latido.

        Histéresis: el episodio empieza al alcanzar el umbral del modelo y solo termina al bajar
        de risk_clear_probability. Una probabilidad que oscila alrededor del umbral no repite la
        alerta. Además, entre dos alertas de la misma máquina pasa al menos alert_cooldown_s.
        """
        # Con datos continuos, un episodio dura muchos latidos: sin histéresis, el aviso se
        # repetiría cada vez que vence el silencio (fatiga de alarmas)
        if machine_id in self._at_risk:
            if prediction.probability < self._risk_clear_probability:
                self._at_risk.discard(machine_id)  # Episodio terminado: se rearma
            return

        if not prediction.is_failure_risk:
            return

        # Empieza un episodio. Se marca aunque el silencio impida avisar, para no avisar a
        # mitad de un episodio que ya empezó
        self._at_risk.add(machine_id)
        now = self._clock()
        last_alert_at = self._last_alert_at.get(machine_id)
        if last_alert_at is not None and now - last_alert_at < self._alert_cooldown_s:
            return

        self._last_alert_at[machine_id] = now
        self._publisher.publish_alert(machine_id, self._failure_alert(prediction))

    @staticmethod
    def _failure_alert(prediction: FailurePrediction) -> dict:
        """Mensaje de alerta según el contrato MQTT."""
        return {
            "tipo": "riesgo_fallo",
            "categoria": "mantenimiento_predictivo",
            "gravedad": "alta",
            "mensaje": f"Riesgo de fallo de proceso: {prediction.probability * 100:.0f} %",
            "probabilidad": round(prediction.probability, 4),
            "umbral": round(prediction.threshold, 4),
            "causas": [
                {"variable": cause.feature, "contribucion": round(cause.contribution, 3)}
                for cause in prediction.top_contributions
            ],
        }

    def _evaluate_rules(self, machine_id: str, reading: MachineReading) -> None:
        """Avisa una vez cuando una regla se activa, y la rearma cuando deja de cumplirse."""
        # Detección de flanco: el desgaste solo sube, así que un silencio por tiempo avisaría
        # una y otra vez durante horas. Se avisa al entrar en la condición y no se repite
        # hasta haber salido de ella (por ejemplo, tras sustituir la herramienta).
        for rule in self._rules:
            key = (machine_id, rule)
            if not rule.is_active(reading):
                self._active_rules.discard(key)
                continue
            if key in self._active_rules:
                continue
            self._active_rules.add(key)
            self._publisher.publish_alert(machine_id, self._rule_alert(rule.alert(reading)))

    @staticmethod
    def _rule_alert(alert: RuleAlert) -> dict:
        """Mensaje de alerta de una regla, según el contrato MQTT."""
        return {
            "tipo": alert.kind,
            "categoria": alert.category,
            "gravedad": alert.severity,
            "mensaje": alert.message,
            **alert.details,
        }

    def _build_machines(self, machine_ids: Iterable[str]) -> dict[str, Machine]:
        """Crea las máquinas restaurando los candados que había antes del reinicio."""
        machine_ids = list(machine_ids)  # Se recorre dos veces: no vale un iterador
        locked_ids = self._load_lockouts(machine_ids)
        return {
            # Con candado, la máquina nace parada: nunca vuelve de un reinicio en marcha
            machine_id: Machine(machine_id, MachineState.STOPPED, locked_out=True)
            if machine_id in locked_ids
            else Machine(machine_id)
            for machine_id in machine_ids
        }

    def _load_lockouts(self, machine_ids: list[str]) -> set[str]:
        """Lee los candados guardados. Si no se puede, bloquea todas las máquinas (fail-safe)."""
        try:
            return self._lockout_store.load()
        except LockoutStoreError:
            # Sin saber qué máquinas están en mantenimiento, ninguna puede arrancar
            logger.critical(
                "No se pueden leer los candados LOTO: se bloquean todas las máquinas",
                exc_info=True,
            )
            return set(machine_ids)

    def _apply_lockout(self, machine: Machine, action: MachineAction) -> CommandResult:
        """Ejecuta un comando de candado y persiste el resultado si se ha ejecutado."""
        result = action(machine)
        if result.outcome != CommandOutcome.EXECUTED:
            return result  # Rechazado: no ha cambiado nada, no hay que guardar

        try:
            self._lockout_store.save(self._locked_machine_ids())
        except LockoutStoreError:
            # No se deshace el cambio: en memoria y en disco, el fallo deja la máquina protegida
            logger.exception("No se pudo guardar el candado de %s", machine.machine_id)
            return CommandResult(
                CommandOutcome.ERROR,
                "Candado cambiado pero no guardado: un reinicio recupera el último estado guardado",
            )
        return result

    def _locked_machine_ids(self) -> set[str]:
        return {machine.machine_id for machine in self._machines.values() if machine.locked_out}

    def _respond(self, machine_id: str, command_id: str, result: CommandResult) -> None:
        self._publisher.publish_response(machine_id, command_id, result.outcome, result.detail)

    def _reject(self, machine_id: str, command_id: str, detail: str) -> None:
        self._respond(machine_id, command_id, CommandResult(CommandOutcome.REJECTED, detail))