import pytest

from notifier.domain.routing import Role, recipients


@pytest.mark.parametrize(
    ("category", "severity", "expected"),
    [
        # El responsable siempre; el Jefe de Turno, solo si es grave
        ("mantenimiento_predictivo", "alta", {Role.MAINTENANCE, Role.SHIFT_SUPERVISOR}),
        ("mantenimiento_preventivo", "media", {Role.MAINTENANCE}),
        ("seguridad", "alta", {Role.HSE, Role.SHIFT_SUPERVISOR}),
        ("medio_ambiente", "media", {Role.HSE}),
        ("logistica", "media", {Role.LOGISTICS}),
    ],
)
def test_alert_goes_to_its_owner_and_to_the_supervisor_when_severe(category, severity, expected):
    assert recipients(category, severity) == expected


def test_critical_alert_goes_to_everyone():
    assert recipients("mantenimiento_predictivo", "critica") == set(Role)


def test_unknown_category_goes_to_the_shift_supervisor():
    # Mejor que alguien la vea a que nadie lo haga
    assert recipients("categoria_nueva", "media") == {Role.SHIFT_SUPERVISOR}


def test_role_values_match_the_scada_vocabulary():
    assert {role.value for role in Role} == {"jefe_turno", "mantenimiento", "ssma", "logistica"}
