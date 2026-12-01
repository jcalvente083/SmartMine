import itertools
import random

import pytest

from maintenance.adapters.timeseries_simulator import TimeSeriesSimulator

MACHINES = {"trituradora-01": "H", "cinta-02": "L"}


def make_simulator(speed: float = 1.0, seed: int = 1802) -> TimeSeriesSimulator:
    # Semilla fija: la misma prueba da siempre los mismos números
    return TimeSeriesSimulator(MACHINES, speed=speed, rng=random.Random(seed))


def test_machine_starts_stopped_until_told_otherwise():
    reading = make_simulator().read("trituradora-01")
    assert reading.rotational_speed_rpm == 0
    assert reading.torque_nm == 0


def test_wear_grows_by_product_type_while_running():
    simulator = make_simulator()
    simulator.set_running("trituradora-01", True)
    simulator.set_running("cinta-02", True)
    for _ in range(10):
        heavy = simulator.read("trituradora-01")
        light = simulator.read("cinta-02")
    assert heavy.tool_wear_min == pytest.approx(50.0)  # H: 5 min por ciclo
    assert light.tool_wear_min == pytest.approx(20.0)  # L: 2 min por ciclo


def test_speed_scales_the_wear_per_tick():
    simulator = make_simulator(speed=0.25)
    simulator.set_running("trituradora-01", True)
    for _ in range(4):
        reading = simulator.read("trituradora-01")
    assert reading.tool_wear_min == pytest.approx(5.0)  # 4 latidos x 5 min x 0,25


def test_stopped_machine_keeps_its_wear():
    simulator = make_simulator()
    simulator.set_running("trituradora-01", True)
    simulator.read("trituradora-01")
    simulator.set_running("trituradora-01", False)
    readings = [simulator.read("trituradora-01") for _ in range(5)]
    assert {reading.tool_wear_min for reading in readings} == {5.0}


def test_replace_tool_resets_the_wear():
    simulator = make_simulator()
    simulator.set_running("trituradora-01", True)
    for _ in range(10):
        simulator.read("trituradora-01")
    simulator.replace_tool("trituradora-01")
    assert simulator.read("trituradora-01").tool_wear_min == pytest.approx(5.0)  # solo un ciclo


def test_temperatures_drift_smoothly():
    # La razón de ser del simulador: una lectura se parece a la anterior
    simulator = make_simulator()
    simulator.set_running("trituradora-01", True)
    temperatures = [simulator.read("trituradora-01").air_temperature_k for _ in range(500)]
    jumps = [abs(b - a) for a, b in itertools.pairwise(temperatures)]
    assert max(jumps) < 1.5


def test_readings_stay_in_physical_ranges():
    simulator = make_simulator()
    simulator.set_running("trituradora-01", True)
    for _ in range(5000):
        reading = simulator.read("trituradora-01")
        assert 290 < reading.air_temperature_k < 310
        assert 5 < reading.process_temperature_k - reading.air_temperature_k < 15
        assert reading.torque_nm >= 0
        assert 1168 <= reading.rotational_speed_rpm <= 2886


def test_same_seed_gives_the_same_simulation():
    first, second = make_simulator(seed=7), make_simulator(seed=7)
    for simulator in (first, second):
        simulator.set_running("trituradora-01", True)
    assert [first.read("trituradora-01") for _ in range(20)] == [
        second.read("trituradora-01") for _ in range(20)
    ]
