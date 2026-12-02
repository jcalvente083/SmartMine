"""Punto de entrada de la pasarela de notificaciones (composition root).

Escucha las alertas de todos los módulos por MQTT y las envía a Telegram según el rol.

Puente entre dos mundos: paho-mqtt entrega los mensajes en su propio hilo de red, y
python-telegram-bot es asíncrono (asyncio). El hilo de paho solo deja cada alerta en una
asyncio.Queue con loop.call_soon_threadsafe; todo lo demás ocurre en el bucle de asyncio.
"""

import asyncio
import contextlib
import logging
import signal
from pathlib import Path

from telegram import Bot

from notifier.adapters.json_user_directory import JsonUserDirectory
from notifier.adapters.telegram_sender import TelegramSender
from notifier.service import NotificationService
from smartmine_common.config import env_int, env_str
from smartmine_common.mqtt_adapter import MqttAdapter, MqttSettings

logger = logging.getLogger("notifier")

MODULE = "notificaciones"
ALERT_TOPIC = "smartmine/+/+/alerta"  # Las alertas de todos los módulos y equipos

# Valor por defecto para desarrollo local; en Docker lo fija el Dockerfile
DEFAULT_USERS_FILE = Path(__file__).resolve().parents[2] / "usuarios.json"

type InboundAlert = tuple[str, dict]


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    # httpx registra cada petición con su URL a nivel INFO, y la URL de la API de Telegram
    # lleva dentro el token del bot: así no acaba nunca en los logs
    logging.getLogger("httpx").setLevel(logging.WARNING)

    asyncio.run(run())


async def run() -> None:
    """Configura la pasarela y atiende alertas hasta recibir SIGTERM o SIGINT."""
    # --- Configuración (variables de entorno)
    token = env_str("TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise SystemExit("Falta TELEGRAM_BOT_TOKEN: la pasarela no puede enviar nada sin él")
    users_file = Path(env_str("USERS_FILE", str(DEFAULT_USERS_FILE)))
    settings = MqttSettings(
        host=env_str("MQTT_HOST", "localhost"),
        port=env_int("MQTT_PORT", 1883),
        client_id=env_str("MQTT_CLIENT_ID", "pasarela-notificaciones"),
        module=MODULE,
        node_id=env_str("NODE_ID", "pasarela-telegram"),
    )

    # Antes de conectar a nada: si el directorio falla, la pasarela no arranca (fail fast)
    directory = JsonUserDirectory(users_file)

    # --- El hilo de paho solo encola; asyncio.Queue no es segura entre hilos, de ahí
    #     call_soon_threadsafe, que pide al bucle de asyncio que haga el put por nosotros
    loop = asyncio.get_running_loop()
    inbox: asyncio.Queue[InboundAlert] = asyncio.Queue()
    mqtt_adapter = MqttAdapter(settings)
    mqtt_adapter.subscribe(
        ALERT_TOPIC,
        lambda topic, payload: loop.call_soon_threadsafe(
            inbox.put_nowait, (device_id_from(topic), payload)
        ),
    )

    stop_event = asyncio.Event()
    install_stop_handlers(loop, stop_event)

    async with Bot(token) as bot:  # Abre y cierra las conexiones del bot
        service = NotificationService(directory, TelegramSender(bot))
        mqtt_adapter.start()
        logger.info("Pasarela de notificaciones en marcha (usuarios en %s)", users_file)
        try:
            await consume(inbox, service, stop_event)
        finally:
            mqtt_adapter.stop()
            logger.info("Pasarela detenida")


async def consume(
    inbox: asyncio.Queue[InboundAlert], service: NotificationService, stop_event: asyncio.Event
) -> None:
    """Atiende las alertas de la cola, una a una, hasta que se pide parar."""
    while not stop_event.is_set():
        try:
            # Con un tiempo máximo, para volver a mirar stop_event aunque no lleguen alertas
            device_id, alert = await asyncio.wait_for(inbox.get(), timeout=1.0)
        except TimeoutError:
            continue
        try:
            await service.handle_alert(device_id, alert)
        except Exception:
            # Red de seguridad: un fallo inesperado con una alerta no puede tumbar la pasarela
            logger.exception("Error inesperado al atender la alerta de %s", device_id)


def device_id_from(topic: str) -> str:
    """Equipo que publica la alerta: smartmine/<modulo>/<device_id>/alerta."""
    return topic.split("/")[2]


def install_stop_handlers(loop: asyncio.AbstractEventLoop, stop_event: asyncio.Event) -> None:
    """Parada ordenada: "docker stop" envía SIGTERM; Ctrl+C, SIGINT."""
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            # Windows no admite add_signal_handler: se usa el manejador clásico, que corre en
            # el hilo principal, y se avisa al bucle de forma segura
            with contextlib.suppress(ValueError):
                signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop_event.set))


if __name__ == "__main__":
    main()