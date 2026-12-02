"""Texto de los avisos: convierte una alerta del contrato MQTT en un mensaje legible en el móvil.

Python puro. Tolera alertas incompletas: llegan por MQTT desde otros nodos, y un campo que falte
no puede impedir que el aviso llegue.
"""

from collections.abc import Mapping

SEVERITY_ICONS = {"critica": "🚨", "alta": "🔴", "media": "🟠", "baja": "🟡"}

# Nombres legibles de las variables del modelo de Mantenimiento. Es presentación: si llega una
# variable que no está aquí, se muestra su nombre técnico.
FEATURE_LABELS = {
    "type_code": "tipo de producto",
    "air_temperature_k": "temperatura del aire",
    "process_temperature_k": "temperatura de proceso",
    "rotational_speed_rpm": "velocidad",
    "torque_nm": "par",
    "tool_wear_min": "desgaste de herramienta",
    "temp_diff_k": "diferencia de temperatura",
    "power_w": "potencia",
    "strain": "sobreesfuerzo",
}


def format_alert(device_id: str, alert: Mapping[str, object]) -> str:
    """Mensaje de texto para una alerta: gravedad y categoría, equipo, mensaje y causas."""
    severity = str(alert.get("gravedad", ""))
    icon = SEVERITY_ICONS.get(severity, "⚪")
    category = str(alert.get("categoria", "sin categoría")).replace("_", " ").capitalize()

    lines = [
        f"{icon} {severity.upper() or 'SIN GRAVEDAD'} · {category}",
        f"Equipo: {device_id}",
        str(alert.get("mensaje", "(sin mensaje)")),
    ]

    causes = alert.get("causas")
    if isinstance(causes, list):
        labels = [
            FEATURE_LABELS.get(str(cause.get("variable")), str(cause.get("variable")))
            for cause in causes
            if isinstance(cause, dict) and "variable" in cause
        ]
        if labels:
            lines.append("Causas principales: " + ", ".join(labels))

    return "\n".join(lines)
