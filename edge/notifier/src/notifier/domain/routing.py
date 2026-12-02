"""Reparto de alertas: qué roles reciben cada alerta según su categoría y su gravedad.

Python puro: no sabe nada de Telegram ni de quién tiene cada rol.
"""

from enum import StrEnum


class Role(StrEnum):
    """Roles de SmartMine: los mismos del SCADA."""

    SHIFT_SUPERVISOR = "jefe_turno"
    MAINTENANCE = "mantenimiento"
    HSE = "ssma"  # Seguridad, Salud y Medio Ambiente
    LOGISTICS = "logistica"


# Responsable de cada categoría de alerta (vocabulario del contrato MQTT)
CATEGORY_OWNERS: dict[str, Role] = {
    "mantenimiento_predictivo": Role.MAINTENANCE,
    "mantenimiento_preventivo": Role.MAINTENANCE,
    "seguridad": Role.HSE,
    "medio_ambiente": Role.HSE,
    "logistica": Role.LOGISTICS,
}


def recipients(category: str, severity: str) -> set[Role]:
    """Roles que deben recibir una alerta.

    - Gravedad "critica": todos los roles.
    - El responsable de la categoría siempre la recibe.
    - El Jefe de Turno recibe todo lo de gravedad "alta" (y lo crítico).
    - Una categoría desconocida va al Jefe de Turno: mejor que alguien la vea a que nadie lo haga.
    """
    if severity == "critica":
        return set(Role)

    owner = CATEGORY_OWNERS.get(category)
    if owner is None:
        return {Role.SHIFT_SUPERVISOR}

    roles = {owner}
    if severity == "alta":
        roles.add(Role.SHIFT_SUPERVISOR)
    return roles
