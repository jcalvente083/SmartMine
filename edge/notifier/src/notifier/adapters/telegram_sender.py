"""Envío de avisos por Telegram con python-telegram-bot."""

from telegram import Bot
from telegram.error import TelegramError

from notifier.ports import SendError


class TelegramSender:
    """Implementa MessageSender sobre un Bot de Telegram ya inicializado.

    El ciclo de vida del Bot (abrir y cerrar sus conexiones) es cosa de main.py: aquí solo se
    usa. Así el adaptador se prueba con un bot falso, sin red.
    """

    def __init__(self, bot: Bot) -> None:
        self._bot = bot

    async def send(self, chat_id: int, text: str) -> None:
        """Envía el texto al chat. Los errores de Telegram se traducen a SendError."""
        try:
            await self._bot.send_message(chat_id=chat_id, text=text)
        except TelegramError as error:
            # "from None" a propósito: los errores de red pueden llevar dentro la URL de la API,
            # y esa URL contiene el token del bot. Solo se conserva el tipo de error.
            raise SendError(
                f"No se pudo enviar el aviso al chat {chat_id}: {type(error).__name__}"
            ) from None
