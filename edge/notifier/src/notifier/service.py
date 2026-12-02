"""Servicio de la pasarela de notificaciones: decide quién recibe cada alerta y se la envía.

Orquesta el dominio (reparto y texto) a través de puertos: no sabe nada de MQTT, ficheros JSON
ni Telegram.
"""

import logging
from collections.abc import Mapping

from notifier.domain.messages import format_alert
from notifier.domain.routing import recipients
from notifier.ports import MessageSender, SendError, UserDirectory

logger = logging.getLogger(__name__)


class NotificationService:
    """Reparte cada alerta entre los roles que deben verla y la envía a sus chats."""

    def __init__(self, directory: UserDirectory, sender: MessageSender) -> None:
        self._directory = directory
        self._sender = sender

    async def handle_alert(self, device_id: str, alert: Mapping[str, object]) -> None:
        """Envía la alerta a todos los chats que la deben recibir."""
        roles = recipients(str(alert.get("categoria", "")), str(alert.get("gravedad", "")))
        chat_ids = self._directory.chat_ids_for(roles)
        if not chat_ids:
            # No es un error del servicio, pero nadie se enteraría: que quede en el log
            logger.warning(
                "Nadie tiene los roles %s: alerta de %s sin destinatarios", roles, device_id
            )
            return

        text = format_alert(device_id, alert)
        # Uno detrás de otro: son pocos chats y así se respeta el límite de envíos de Telegram.
        # Ordenados, para que el orden sea siempre el mismo (y las pruebas, reproducibles).
        for chat_id in sorted(chat_ids):
            try:
                await self._sender.send(chat_id, text)
            except SendError as error:
                # Un chat que falla (bloqueado, red caída) no puede dejar sin aviso a los demás
                logger.error("%s", error)