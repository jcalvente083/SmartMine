import asyncio

import pytest
from telegram.error import NetworkError

from notifier.adapters.telegram_sender import TelegramSender
from notifier.ports import SendError

FAKE_TOKEN = "123456:SECRETO-DE-PRUEBA"


class FakeBot:
    """Bot de Telegram falso: anota los envíos o falla como lo haría la red."""

    def __init__(self, error: Exception | None = None) -> None:
        self.sent: list[tuple[int, str]] = []
        self.error = error

    async def send_message(self, chat_id: int, text: str) -> None:
        if self.error is not None:
            raise self.error
        self.sent.append((chat_id, text))


def test_send_delivers_text_to_chat():
    bot = FakeBot()
    asyncio.run(TelegramSender(bot).send(42, "Hola"))
    assert bot.sent == [(42, "Hola")]


def test_telegram_error_becomes_send_error():
    bot = FakeBot(error=NetworkError("sin conexión"))
    with pytest.raises(SendError):
        asyncio.run(TelegramSender(bot).send(42, "Hola"))


def test_send_error_never_carries_the_token():
    # Un error de red con la URL de la API dentro (y con ella, el token)
    url = f"https://api.telegram.org/bot{FAKE_TOKEN}/sendMessage"
    bot = FakeBot(error=NetworkError(f"httpx.ConnectError: {url}"))

    with pytest.raises(SendError) as caught:
        asyncio.run(TelegramSender(bot).send(42, "Hola"))

    assert FAKE_TOKEN not in str(caught.value)
    assert caught.value.__cause__ is None  # tampoco en la cadena de excepciones
    assert caught.value.__suppress_context__  # ni en el contexto que mostraría un traceback
