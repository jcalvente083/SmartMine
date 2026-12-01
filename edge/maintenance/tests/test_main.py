import pytest

from maintenance.adapters.timeseries_simulator import TimeSeriesSimulator
from maintenance.main import build_plant, parse_machine_types
from smartmine_common.config import ConfigError


def test_machine_types_are_parsed_in_order():
    assert parse_machine_types(["trituradora-01:H", "cinta-02:L"]) == {
        "trituradora-01": "H",
        "cinta-02": "L",
    }


def test_spaces_around_id_and_type_are_ignored():
    assert parse_machine_types([" molino-03 : M "]) == {"molino-03": "M"}


@pytest.mark.parametrize(
    "item",
    [
        "trituradora-01",  # sin separador
        ":H",  # sin id
        "trituradora-01:X",  # tipo que no existe
        "trituradora-01:",  # sin tipo
    ],
)
def test_malformed_item_raises_config_error(item):
    with pytest.raises(ConfigError):
        parse_machine_types([item])


def test_repeated_machine_raises_config_error():
    with pytest.raises(ConfigError):
        parse_machine_types(["cinta-02:L", "cinta-02:H"])


def test_timeseries_plant_reads_and_acts_with_the_same_simulator(tmp_path):
    sensors, actuator = build_plant("timeseries", {"cinta-02": "L"}, tmp_path / "x.csv", 0.25)
    # Un solo objeto: lo que ordena el actuador es lo que luego leen los sensores
    assert sensors is actuator
    assert isinstance(sensors, TimeSeriesSimulator)


def test_unknown_simulator_raises_config_error(tmp_path):
    with pytest.raises(ConfigError):
        build_plant("realidad-virtual", {"cinta-02": "L"}, tmp_path / "x.csv", 0.25)
