"""Directorio de usuarios en un fichero JSON.

Formato:

    {"usuarios": [{"nombre": "Ana", "chat_id": 123456789, "rol": "jefe_turno"}, ...]}

Una persona con varios roles aparece una vez por rol, con el mismo chat_id.
"""

import json
from pathlib import Path

from notifier.domain.routing import Role
from notifier.ports import UserDirectoryError


class JsonUserDirectory:
    """Implementa UserDirectory sobre un fichero JSON, leído una vez al arrancar."""

    def __init__(self, path: Path) -> None:
        """Lee y valida el fichero.

        Raises:
            UserDirectoryError: si no existe, no es JSON válido o algún usuario está mal escrito.
        """
        # Fail fast, no fail-safe: sin directorio nadie recibiría las alertas, y en silencio.
        # Mejor que el servicio no arranque y el error salga en los logs.
        self._chats_by_role: dict[Role, set[int]] = {role: set() for role in Role}
        for chat_id, role in self._load(path):
            self._chats_by_role[role].add(chat_id)

    def chat_ids_for(self, roles: set[Role]) -> set[int]:
        """Chats de las personas que tienen alguno de esos roles, sin repetir."""
        result: set[int] = set()
        for role in roles:
            result |= self._chats_by_role[role]
        return result

    @staticmethod
    def _load(path: Path) -> list[tuple[int, Role]]:
        """Lee el fichero y devuelve un (chat_id, rol) por cada entrada, ya validado."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise UserDirectoryError(f"No existe el directorio de usuarios {path}") from error
        except (OSError, json.JSONDecodeError) as error:
            raise UserDirectoryError(f"No se puede leer {path}") from error

        if not isinstance(data, dict) or not isinstance(data.get("usuarios"), list):
            raise UserDirectoryError(f"Falta la lista 'usuarios' en {path}")

        result: list[tuple[int, Role]] = []
        for position, user in enumerate(data["usuarios"], start=1):
            if not isinstance(user, dict):
                raise UserDirectoryError(f"Usuario {position} en {path}: no es un objeto")

            chat_id = user.get("chat_id")
            # bool es subclase de int en Python: un "chat_id": true pasaría como el chat 1
            if not isinstance(chat_id, int) or isinstance(chat_id, bool):
                raise UserDirectoryError(f"Usuario {position} en {path}: chat_id no es un número")

            role_name = user.get("rol")
            try:
                role = Role(role_name)
            except ValueError:
                raise UserDirectoryError(
                    f"Usuario {position} en {path}: rol '{role_name}' no es válido"
                ) from None

            result.append((chat_id, role))
        return result
