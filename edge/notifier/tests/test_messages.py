from notifier.domain.messages import format_alert

RISK_ALERT = {
    "tipo": "riesgo_fallo",
    "categoria": "mantenimiento_predictivo",
    "gravedad": "alta",
    "mensaje": "Riesgo de fallo de proceso: 98 %",
    "probabilidad": 0.9801,
    "umbral": 0.7006,
    "causas": [
        {"variable": "power_w", "contribucion": 9.539},
        {"variable": "rotational_speed_rpm", "contribucion": 3.519},
        {"variable": "air_temperature_k", "contribucion": 0.861},
    ],
}

PREVENTIVE_ALERT = {
    "tipo": "sustituir_herramienta",
    "categoria": "mantenimiento_preventivo",
    "gravedad": "media",
    "mensaje": "Herramienta con 200 min de desgaste: sustituirla (límite 200 min)",
    "desgaste_herramienta_min": 200.0,
    "limite_min": 200.0,
}


def test_risk_alert_message():
    assert format_alert("molino-03", RISK_ALERT) == (
        "🔴 ALTA · Mantenimiento predictivo\n"
        "Equipo: molino-03\n"
        "Riesgo de fallo de proceso: 98 %\n"
        "Causas principales: potencia, velocidad, temperatura del aire"
    )


def test_preventive_alert_message_has_no_causes_line():
    assert format_alert("trituradora-01", PREVENTIVE_ALERT) == (
        "🟠 MEDIA · Mantenimiento preventivo\n"
        "Equipo: trituradora-01\n"
        "Herramienta con 200 min de desgaste: sustituirla (límite 200 min)"
    )


def test_unknown_variable_is_shown_with_its_technical_name():
    alert = {**RISK_ALERT, "causas": [{"variable": "vibracion_rms", "contribucion": 2.0}]}
    assert format_alert("molino-03", alert).endswith("Causas principales: vibracion_rms")


def test_unknown_severity_gets_a_neutral_icon():
    assert format_alert("molino-03", {**RISK_ALERT, "gravedad": "rarisima"}).startswith("⚪")


def test_incomplete_alert_still_produces_a_message():
    # Llega por MQTT desde otro nodo: un campo que falte no puede impedir el aviso
    message = format_alert("cinta-02", {})
    assert "cinta-02" in message
    assert message.startswith("⚪ SIN GRAVEDAD")


def test_alert_with_wrong_types_still_produces_a_message():
    message = format_alert("cinta-02", {"gravedad": 3, "categoria": 7, "mensaje": 42})
    assert "cinta-02" in message
