import pytest

from maintenance.domain.reading import MachineReading
from maintenance.domain.rules import ToolWearRule


def reading_with_wear(wear_min: float) -> MachineReading:
    return MachineReading(298.1, 308.6, 1551.0, 42.8, wear_min)


@pytest.mark.parametrize(
    ("wear_min", "expected"),
    [
        (0.0, False),
        (199.9, False),  # justo por debajo
        (200.0, True),  # en el umbral: ya hay que cambiarla
        (230.0, True),
    ],
)
def test_tool_wear_rule_activates_at_the_threshold(wear_min, expected):
    assert ToolWearRule().is_active(reading_with_wear(wear_min)) is expected


def test_threshold_is_configurable():
    rule = ToolWearRule(threshold_min=150.0)
    assert rule.is_active(reading_with_wear(150.0))
    assert not rule.is_active(reading_with_wear(149.0))


def test_alert_is_a_preventive_maintenance_warning():
    alert = ToolWearRule().alert(reading_with_wear(201.2))
    assert alert.kind == "sustituir_herramienta"
    assert alert.category == "mantenimiento_preventivo"
    assert alert.severity == "media"  # planificar, no un riesgo inminente


def test_alert_explains_wear_and_limit():
    alert = ToolWearRule().alert(reading_with_wear(201.2))
    assert "201" in alert.message
    assert "200" in alert.message
    assert alert.details == {"desgaste_herramienta_min": 201.2, "limite_min": 200.0}


def test_rules_can_be_used_as_keys():
    # El servicio recuerda qué reglas están activas en cada máquina: necesita poder usarlas
    # como clave de un conjunto o un diccionario
    assert {ToolWearRule(), ToolWearRule()} == {ToolWearRule()}
