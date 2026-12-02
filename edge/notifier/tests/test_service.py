import asyncio
import logging

from notifier.domain.routing import Role
from notifier.ports import SendError
from notifier.service import NotificationService

SUPERVISOR_CHAT = 1
MAINTENANCE_CHAT = 2

RISK_ALERT = {
    "categoria": "mantenimiento_predictivo",
    "gravedad": "alta",
    "mensaje": "Riesgo de fallo de proceso: 98 %",
}
PREVENTIVE_ALERT = {
    "categoria": "mantenimiento_preventivo",
    "gravedad": "media",
    "mensaje": "Herramienta con 200 min de desgaste: sustituirla (límite 200 min)",
}


class FakeDirectory:
    """Directorio en memoria: rol → chats."""

    def __init__(self, chats_by_role: dict[Role, set[int]]) -> None:
        self.chats_by_role = chats_by_role

    def chat_ids_for(self, roles: set[Role]) -> set[int]:
        return set().union(*(self.chats_by_role.get(role, set()) for role in roles))


class FakeSender:
    """Canal de envío falso: anota los mensajes y puede fallar con algunos chats."""

    def __init__(self, failing_chats: set[int] | None = None) -> None:
        self.sent: list[tuple[int, str]] = []
        self.failing_chats = failing_chats or set()

    async def send(self, chat_id: int, text: str) -> None:
        if chat_id in self.failing_chats:
            raise SendError(f"No se pudo enviar el aviso al chat {chat_id}: Forbidden")
        self.sent.append((chat_id, text))


def make_service(sender: FakeSender, chats_by_role=None) -> NotificationService:
    directory = FakeDirectory(
        chats_by_role
        if chats_by_role is not None
        else {Role.SHIFT_SUPERVISOR: {SUPERVISOR_CHAT}, Role.MAINTENANCE: {MAINTENANCE_CHAT}}
    )
    return NotificationService(directory, sender)


def test_severe_alert_reaches_the_owner_and_the_supervisor():
    sender = FakeSender()
    asyncio.run(make_service(sender).handle_alert("molino-03", RISK_ALERT))
    assert [chat_id for chat_id, _ in sender.sent] == [SUPERVISOR_CHAT, MAINTENANCE_CHAT]


def test_medium_alert_reaches_only_the_owner():
    sender = FakeSender()
    asyncio.run(make_service(sender).handle_alert("trituradora-01", PREVENTIVE_ALERT))
    assert [chat_id for chat_id, _ in sender.sent] == [MAINTENANCE_CHAT]


def test_message_text_is_the_formatted_alert():
    sender = FakeSender()
    asyncio.run(make_service(sender).handle_alert("trituradora-01", PREVENTIVE_ALERT))
    _, text = sender.sent[0]
    assert text.startswith("🟠 MEDIA · Mantenimiento preventivo")
    assert "Equipo: trituradora-01" in text


def test_failing_chat_does_not_block_the_others(caplog):
    sender = FakeSender(failing_chats={SUPERVISOR_CHAT})
    with caplog.at_level(logging.ERROR):
        asyncio.run(make_service(sender).handle_alert("molino-03", RISK_ALERT))

    assert [chat_id for chat_id, _ in sender.sent] == [MAINTENANCE_CHAT]
    assert any(record.levelno == logging.ERROR for record in caplog.records)


def test_alert_without_recipients_is_logged(caplog):
    sender = FakeSender()
    with caplog.at_level(logging.WARNING):
        asyncio.run(make_service(sender, chats_by_role={}).handle_alert("molino-03", RISK_ALERT))

    assert sender.sent == []
    assert any(record.levelno == logging.WARNING for record in caplog.records)
