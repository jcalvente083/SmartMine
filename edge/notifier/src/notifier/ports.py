"""Puertos de la pasarela de notificaciones: lo que el servicio necesita del exterior."""

from typing import Protocol

from notifier.domain.routing import Role


class SendError(Exception):
    """No se pudo entregar un mensaje."""


class MessageSender(Protocol):
    """Canal por el que salen los avisos (hoy, Telegram)."""

    async def send(self, chat_id: int, text: str) -> None:
        """Envía un mensaje de texto a un chat.

        Raises:
            SendError: si no se pudo entregar (red caída, chat bloqueado, token inválido...).
        """
        ...


class UserDirectoryError(Exception):
    """El directorio de usuarios no se puede leer o tiene un formato incorrecto."""


class UserDirectory(Protocol):
    """Quién tiene cada rol: relaciona roles con chats de Telegram."""

    def chat_ids_for(self, roles: set[Role]) -> set[int]:
        """Chats de las personas que tienen alguno de esos roles, sin repetir."""
        ...
