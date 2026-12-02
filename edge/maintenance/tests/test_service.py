import logging
from dataclasses import replace

import pytest

from maintenance.domain.machine import MachineState
from maintenance.domain.prediction import FailurePrediction, FeatureContribution
from maintenance.domain.reading import MachineReading
from maintenance.domain.rules import ToolWearRule
from maintenance.ports import LockoutStoreError
from maintenance.service import MaintenanceService

# Máquina → tipo de producto (L/M/H): la configuración con la que arranca el nodo
MACHINES = {"trituradora-01": "H", "cinta-02": "L"}
MACHINE_IDS = list(MACHINES)
THRESHOLD = 0.7


class FakeSensorReader:
    def __init__(self) -> None:
        self.reading = MachineReading(298.1, 308.6, 1551.0, 42.8, 108.0)

    def read(self, machine_id: str) -> MachineReading:
        return self.reading


class FakeEventPublisher:
    def __init__(self) -> None:
        self.telemetry: list[tuple[str, dict]] = []
        self.responses: list[tuple[str, str, str, str]] = []
        self.alerts: list[tuple[str, dict]] = []

    def publish_telemetry(self, device_id, values):
        self.telemetry.append((device_id, dict(values)))

    def publish_response(self, device_id, command_id, outcome, detail):
        self.responses.append((device_id, command_id, outcome, detail))

    def publish_alert(self, device_id, alert):
        self.alerts.append((device_id, dict(alert)))


class FakeLockoutStore:
    """Almacén de candados en memoria. Puede simular un fallo al leer o al escribir."""

    def __init__(
        self,
        locked: set[str] | None = None,
        fail_on_load: bool = False,
        fail_on_save: bool = False,
    ) -> None:
        self.locked = set(locked or ())
        self.fail_on_load = fail_on_load
        self.fail_on_save = fail_on_save
        self.saved: list[set[str]] = []  # Historial de guardados, para comprobar cuándo se escribe

    def load(self) -> set[str]:
        if self.fail_on_load:
            raise LockoutStoreError("Almacén de candados ilegible")
        return set(self.locked)

    def save(self, locked_machine_ids: set[str]) -> None:
        if self.fail_on_save:
            raise LockoutStoreError("No se pudo escribir el almacén de candados")
        self.locked = set(locked_machine_ids)
        self.saved.append(set(locked_machine_ids))


class FakeActuator:
    """Actuador que anota cada orden recibida, en orden."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def set_running(self, machine_id: str, running: bool) -> None:
        self.calls.append(("set_running", machine_id, running))

    def replace_tool(self, machine_id: str) -> None:
        self.calls.append(("replace_tool", machine_id))


class FakePredictor:
    """Predictor con la probabilidad fijada por tipo de producto. Puede simular un fallo."""

    def __init__(self) -> None:
        self.probabilities = {"L": 0.1, "M": 0.1, "H": 0.1}
        self.fail = False
        self.calls: list[str] = []  # Tipo de producto de cada predicción, en orden

    def predict(self, reading: MachineReading, product_type: str) -> FailurePrediction:
        self.calls.append(product_type)
        if self.fail:
            raise RuntimeError("El modelo ha fallado")
        return FailurePrediction(
            probability=self.probabilities[product_type],
            threshold=THRESHOLD,
            top_contributions=(
                FeatureContribution("power_w", 1.2345),
                FeatureContribution("torque_nm", 0.4321),
            ),
        )


class FakeClock:
    """Reloj controlado por la prueba: avanzar 30 s no cuesta esperar 30 s."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def publisher() -> FakeEventPublisher:
    return FakeEventPublisher()


@pytest.fixture
def store() -> FakeLockoutStore:
    return FakeLockoutStore()


@pytest.fixture
def sensors() -> FakeSensorReader:
    return FakeSensorReader()


@pytest.fixture
def actuator() -> FakeActuator:
    return FakeActuator()


@pytest.fixture
def predictor() -> FakePredictor:
    return FakePredictor()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def build_service(
    publisher, store, predictor=None, clock=None, actuator=None, sensors=None
) -> MaintenanceService:
    return MaintenanceService(
        MACHINES,
        sensors or FakeSensorReader(),
        actuator or FakeActuator(),
        predictor or FakePredictor(),
        publisher,
        store,
        clock=clock or FakeClock(),
        alert_cooldown_s=30.0,
        rules=(ToolWearRule(),),
    )


@pytest.fixture
def service(publisher, store, predictor, clock, actuator, sensors) -> MaintenanceService:
    return build_service(publisher, store, predictor, clock, actuator, sensors)


# --- latido: telemetría ----------------------------------------------------------


def test_tick_publishes_telemetry_for_every_machine(service, publisher):
    service.tick()
    assert [device_id for device_id, _ in publisher.telemetry] == [
        "trituradora-01",
        "cinta-02",
    ]


def test_tick_telemetry_follows_mqtt_contract(service, publisher):
    service.tick()
    _, values = publisher.telemetry[0]
    assert values == {
        "temperatura_aire_k": 298.1,
        "temperatura_proceso_k": 308.6,
        "velocidad_rpm": 1551.0,
        "torque_nm": 42.8,
        "desgaste_herramienta_min": 108.0,
        "modo_operacion": "operando",
        "bloqueo_loto": 0,
        "probabilidad_fallo": 0.1,
    }


def test_stopped_machine_reports_zero_speed_and_torque(service, publisher):
    service.handle_command("trituradora-01", "cmd-1", "stop")
    service.tick()
    _, values = publisher.telemetry[0]
    assert values["velocidad_rpm"] == 0
    assert values["torque_nm"] == 0
    assert values["temperatura_aire_k"] == 298.1  # la temperatura no desaparece al parar
    assert values["modo_operacion"] == "parada"


# --- comandos por máquina --------------------------------------------------------


def test_stop_command_stops_machine_and_acknowledges(service, publisher):
    service.handle_command("trituradora-01", "cmd-1", "stop")
    assert service.state_of("trituradora-01") == MachineState.STOPPED
    assert publisher.responses == [("trituradora-01", "cmd-1", "ejecutado", "")]


def test_command_for_unknown_machine_is_rejected(service, publisher):
    service.handle_command("maquina-fantasma", "cmd-1", "stop")
    device_id, command_id, outcome, detail = publisher.responses[0]
    assert (device_id, command_id, outcome) == (
        "maquina-fantasma",
        "cmd-1",
        "rechazado",
    )
    assert detail


def test_unknown_command_is_rejected(service, publisher):
    service.handle_command("trituradora-01", "cmd-1", "despegar")
    _, _, outcome, detail = publisher.responses[0]
    assert outcome == "rechazado"
    assert detail
    assert service.state_of("trituradora-01") == MachineState.OPERATING


# --- emergencia global -------------------------------------------------------------


def test_emergency_stop_affects_every_machine(service, publisher):
    service.handle_emergency("cmd-e", "estop")
    assert service.state_of("trituradora-01") == MachineState.EMERGENCY
    assert service.state_of("cinta-02") == MachineState.EMERGENCY
    assert len(publisher.responses) == 2  # un ACK por máquina


def test_start_after_emergency_is_rejected(service, publisher):
    service.handle_emergency("cmd-e", "estop")
    service.handle_command("trituradora-01", "cmd-2", "start")
    _, _, outcome, _ = publisher.responses[-1]
    assert outcome == "rechazado"


def test_reset_leaves_every_machine_stopped(service):
    service.handle_emergency("cmd-e", "estop")
    service.handle_emergency("cmd-r", "reset")
    assert service.state_of("trituradora-01") == MachineState.STOPPED
    assert service.state_of("cinta-02") == MachineState.STOPPED


def test_unknown_emergency_command_is_ignored(service, publisher):
    service.handle_emergency("cmd-x", "otra-cosa")
    assert publisher.responses == []
    assert service.state_of("trituradora-01") == MachineState.OPERATING


# --- candado LOTO y su persistencia ------------------------------------------------


def test_start_maintenance_locks_machine_and_saves_lockouts(service, publisher, store):
    service.handle_command("trituradora-01", "cmd-1", "stop")
    service.handle_command("trituradora-01", "cmd-2", "iniciar_mantenimiento")
    assert service.is_locked_out("trituradora-01")
    assert store.saved == [{"trituradora-01"}]
    assert publisher.responses[-1] == ("trituradora-01", "cmd-2", "ejecutado", "")


def test_end_maintenance_unlocks_machine_and_saves_lockouts(service, store):
    service.handle_command("trituradora-01", "cmd-1", "stop")
    service.handle_command("trituradora-01", "cmd-2", "iniciar_mantenimiento")
    service.handle_command("trituradora-01", "cmd-3", "finalizar_mantenimiento")
    assert not service.is_locked_out("trituradora-01")
    assert store.saved[-1] == set()


def test_rejected_lockout_command_does_not_touch_the_store(service, publisher, store):
    service.handle_command("trituradora-01", "cmd-1", "iniciar_mantenimiento")  # está en marcha
    _, _, outcome, _ = publisher.responses[-1]
    assert outcome == "rechazado"
    assert store.saved == []


def test_lockouts_are_restored_on_startup(publisher):
    service = build_service(publisher, FakeLockoutStore(locked={"cinta-02"}))

    # Un candado restaurado implica máquina parada: nunca vuelve del reinicio en marcha
    assert service.is_locked_out("cinta-02")
    assert service.state_of("cinta-02") == MachineState.STOPPED
    assert not service.is_locked_out("trituradora-01")

    service.handle_command("cinta-02", "cmd-1", "start")
    _, _, outcome, _ = publisher.responses[-1]
    assert outcome == "rechazado"


def test_unreadable_store_locks_every_machine(publisher, caplog):
    with caplog.at_level(logging.CRITICAL):
        service = build_service(publisher, FakeLockoutStore(fail_on_load=True))

    # Fail-safe: si no sabemos qué máquinas tienen candado, las bloqueamos todas
    assert all(service.is_locked_out(machine_id) for machine_id in MACHINE_IDS)
    assert any(record.levelno == logging.CRITICAL for record in caplog.records)


def test_save_failure_is_reported_as_error(publisher):
    service = build_service(publisher, FakeLockoutStore(fail_on_save=True))
    service.handle_command("trituradora-01", "cmd-1", "stop")
    service.handle_command("trituradora-01", "cmd-2", "iniciar_mantenimiento")

    _, _, outcome, detail = publisher.responses[-1]
    assert outcome == "error"
    assert detail
    # El candado se mantiene en memoria: ante la duda, la máquina sigue protegida
    assert service.is_locked_out("trituradora-01")


# --- predicción de fallos y alertas ------------------------------------------------


def test_prediction_uses_each_machine_product_type(service, predictor):
    service.tick()
    assert predictor.calls == ["H", "L"]


def test_only_operating_machines_are_predicted(service, predictor):
    service.handle_command("cinta-02", "cmd-1", "stop")
    service.tick()
    # Una máquina parada da velocidad y par 0: el modelo nunca vio esos valores
    assert predictor.calls == ["H"]


def test_stopped_machine_telemetry_has_no_failure_probability(service, publisher):
    service.handle_command("trituradora-01", "cmd-1", "stop")
    service.tick()
    _, values = publisher.telemetry[0]
    assert "probabilidad_fallo" not in values


def test_no_alert_below_threshold(service, publisher):
    service.tick()
    assert publisher.alerts == []


def test_failure_risk_publishes_alert_following_contract(service, publisher, predictor):
    predictor.probabilities["H"] = 0.8312345
    service.tick()
    assert publisher.alerts == [
        (
            "trituradora-01",
            {
                "tipo": "riesgo_fallo",
                "categoria": "mantenimiento_predictivo",
                "gravedad": "alta",
                "mensaje": "Riesgo de fallo de proceso: 83 %",
                "probabilidad": 0.8312,
                "umbral": 0.7,
                "causas": [
                    {"variable": "power_w", "contribucion": 1.234},
                    {"variable": "torque_nm", "contribucion": 0.432},
                ],
            },
        )
    ]


def test_alert_is_not_repeated_during_cooldown(service, publisher, predictor, clock):
    predictor.probabilities["H"] = 0.9
    service.tick()
    clock.now += 29.9
    service.tick()
    assert len(publisher.alerts) == 1


def test_long_risk_episode_alerts_only_once(service, publisher, predictor, clock):
    predictor.probabilities["H"] = 0.9
    for _ in range(5):
        service.tick()
        clock.now += 30.0  # aunque venza el silencio, el episodio sigue
    assert len(publisher.alerts) == 1


def test_probability_oscillating_around_threshold_does_not_repeat(
    service, publisher, predictor, clock
):
    for probability in (0.75, 0.65, 0.75, 0.6, 0.8):  # nunca baja de 0,5
        predictor.probabilities["H"] = probability
        service.tick()
        clock.now += 30.0
    assert len(publisher.alerts) == 1


def test_new_episode_after_clearing_alerts_again(service, publisher, predictor, clock):
    predictor.probabilities["H"] = 0.9
    service.tick()
    predictor.probabilities["H"] = 0.3  # baja de 0,5: el episodio termina
    clock.now += 30.0
    service.tick()
    predictor.probabilities["H"] = 0.9  # empieza otro
    clock.now += 30.0
    service.tick()
    assert len(publisher.alerts) == 2


def test_new_episode_within_cooldown_is_not_alerted(service, publisher, predictor, clock):
    predictor.probabilities["H"] = 0.9
    service.tick()
    predictor.probabilities["H"] = 0.3
    clock.now += 5.0
    service.tick()
    predictor.probabilities["H"] = 0.9
    clock.now += 5.0
    service.tick()
    assert len(publisher.alerts) == 1  # el silencio mínimo sigue protegiendo


def test_stopping_the_machine_ends_the_risk_episode(service, publisher, predictor, clock):
    predictor.probabilities["H"] = 0.9
    service.tick()
    service.handle_command("trituradora-01", "cmd-1", "stop")
    service.tick()
    service.handle_command("trituradora-01", "cmd-2", "start")
    clock.now += 30.0
    service.tick()  # vuelve a arrancar en riesgo: es un episodio nuevo
    assert len(publisher.alerts) == 2


def test_cooldown_is_per_machine(service, publisher, predictor, clock):
    predictor.probabilities["H"] = 0.9
    service.tick()  # alerta de la trituradora
    clock.now += 10.0
    predictor.probabilities["L"] = 0.9
    service.tick()  # la cinta avisa; la trituradora sigue en silencio
    assert [device_id for device_id, _ in publisher.alerts] == ["trituradora-01", "cinta-02"]


def test_predictor_failure_does_not_stop_telemetry(service, publisher, predictor, caplog):
    predictor.fail = True
    with caplog.at_level(logging.ERROR):
        service.tick()

    # La predicción es un aviso, no una función de seguridad: la telemetría sigue
    assert len(publisher.telemetry) == 2
    assert "probabilidad_fallo" not in publisher.telemetry[0][1]
    assert publisher.alerts == []
    assert any(record.levelno == logging.ERROR for record in caplog.records)


# --- actuador: el dominio decide, el actuador ejecuta ------------------------------


def test_startup_syncs_actuator_with_every_machine(service, actuator):
    assert actuator.calls == [
        ("set_running", "trituradora-01", True),
        ("set_running", "cinta-02", True),
    ]


def test_startup_keeps_restored_lockout_machine_stopped(publisher):
    actuator = FakeActuator()
    build_service(publisher, FakeLockoutStore(locked={"cinta-02"}), actuator=actuator)
    assert ("set_running", "cinta-02", False) in actuator.calls


def test_stop_command_stops_the_physical_machine(service, actuator):
    actuator.calls.clear()
    service.handle_command("trituradora-01", "cmd-1", "stop")
    assert actuator.calls == [("set_running", "trituradora-01", False)]


def test_start_command_starts_the_physical_machine(service, actuator):
    service.handle_command("trituradora-01", "cmd-1", "stop")
    actuator.calls.clear()
    service.handle_command("trituradora-01", "cmd-2", "start")
    assert actuator.calls == [("set_running", "trituradora-01", True)]


def test_rejected_command_does_not_touch_the_actuator(service, actuator):
    service.handle_emergency("cmd-e", "estop")
    actuator.calls.clear()
    service.handle_command("trituradora-01", "cmd-1", "start")  # rechazado: emergencia
    assert actuator.calls == []


def test_emergency_stop_stops_every_physical_machine(service, actuator):
    actuator.calls.clear()
    service.handle_emergency("cmd-e", "estop")
    assert actuator.calls == [
        ("set_running", "trituradora-01", False),
        ("set_running", "cinta-02", False),
    ]


def test_replace_tool_with_lockout_resets_the_tool(service, publisher, actuator):
    service.handle_command("trituradora-01", "cmd-1", "stop")
    service.handle_command("trituradora-01", "cmd-2", "iniciar_mantenimiento")
    actuator.calls.clear()
    service.handle_command("trituradora-01", "cmd-3", "sustituir_herramienta")
    assert actuator.calls == [("replace_tool", "trituradora-01")]
    assert publisher.responses[-1] == ("trituradora-01", "cmd-3", "ejecutado", "")


def test_replace_tool_without_lockout_is_rejected(service, publisher, actuator):
    service.handle_command("trituradora-01", "cmd-1", "stop")
    actuator.calls.clear()
    service.handle_command("trituradora-01", "cmd-2", "sustituir_herramienta")
    _, _, outcome, _ = publisher.responses[-1]
    assert outcome == "rechazado"
    assert actuator.calls == []


# --- reglas de mantenimiento: avisar al activarse, no en cada latido ---------------


def set_wear(sensors: FakeSensorReader, wear_min: float) -> None:
    sensors.reading = replace(sensors.reading, tool_wear_min=wear_min)


def rule_alerts(publisher: FakeEventPublisher) -> list[tuple[str, dict]]:
    return [alert for alert in publisher.alerts if alert[1]["tipo"] == "sustituir_herramienta"]


def test_worn_tool_publishes_preventive_alert_following_contract(service, publisher, sensors):
    set_wear(sensors, 210.0)
    service.tick()
    assert rule_alerts(publisher)[0] == (
        "trituradora-01",
        {
            "tipo": "sustituir_herramienta",
            "categoria": "mantenimiento_preventivo",
            "gravedad": "media",
            "mensaje": "Herramienta con 210 min de desgaste: sustituirla (límite 200 min)",
            "desgaste_herramienta_min": 210.0,
            "limite_min": 200.0,
        },
    )


def test_no_preventive_alert_below_the_limit(service, publisher, sensors):
    set_wear(sensors, 199.0)
    service.tick()
    assert rule_alerts(publisher) == []


def test_preventive_alert_is_not_repeated_while_the_tool_stays_worn(service, publisher, sensors):
    set_wear(sensors, 210.0)
    for _ in range(5):
        service.tick()
    assert [device_id for device_id, _ in rule_alerts(publisher)] == ["trituradora-01", "cinta-02"]


def test_preventive_alert_rearms_after_replacing_the_tool(service, publisher, sensors):
    set_wear(sensors, 210.0)
    service.tick()
    set_wear(sensors, 0.0)  # herramienta nueva
    service.tick()
    set_wear(sensors, 205.0)  # se vuelve a gastar
    service.tick()
    assert len(rule_alerts(publisher)) == 4  # dos máquinas x dos episodios


def test_stopped_machine_with_worn_tool_is_also_warned(service, publisher, sensors):
    # Un aviso de mantenimiento sirve para planificar, aunque la máquina esté parada
    service.handle_command("trituradora-01", "cmd-1", "stop")
    set_wear(sensors, 210.0)
    service.tick()
    assert "trituradora-01" in [device_id for device_id, _ in rule_alerts(publisher)]