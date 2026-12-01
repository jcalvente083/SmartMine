"""Actuador que no hace nada, para simuladores que no tienen máquina física que mover."""


class NullActuator:
    """Implementa MachineActuator sin efecto (patrón Null Object).

    Ai4iSimulator reproduce filas grabadas: no se puede arrancar, parar ni cambiarle la
    herramienta. Con este actuador, el servicio no necesita saber qué simulador tiene detrás.
    """

    def set_running(self, machine_id: str, running: bool) -> None:
        """No hace nada: las filas grabadas no se pueden arrancar ni parar."""

    def replace_tool(self, machine_id: str) -> None:
        """No hace nada: el desgaste de las filas grabadas no se puede reiniciar."""
