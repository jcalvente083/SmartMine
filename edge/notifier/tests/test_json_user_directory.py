import json
from pathlib import Path

import pytest

from notifier.adapters.json_user_directory import JsonUserDirectory
from notifier.domain.routing import Role
from notifier.ports import UserDirectoryError

EXAMPLE_FILE = Path(__file__).resolve().parents[1] / "usuarios.example.json"

USERS = [
    {"nombre": "Ana", "chat_id": 1, "rol": "jefe_turno"},
    {"nombre": "Luis", "chat_id": 2, "rol": "mantenimiento"},
    {"nombre": "Marta", "chat_id": 3, "rol": "ssma"},
    {"nombre": "Ana", "chat_id": 1, "rol": "mantenimiento"},  # Ana tiene dos roles
]


def write_users(tmp_path: Path, content) -> Path:
    path = tmp_path / "usuarios.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    return path


@pytest.fixture
def directory(tmp_path) -> JsonUserDirectory:
    return JsonUserDirectory(write_users(tmp_path, {"usuarios": USERS}))


def test_chats_of_a_role(directory):
    assert directory.chat_ids_for({Role.SHIFT_SUPERVISOR}) == {1}


def test_chats_of_several_roles_are_joined(directory):
    assert directory.chat_ids_for({Role.SHIFT_SUPERVISOR, Role.HSE}) == {1, 3}


def test_person_with_two_matching_roles_gets_one_message(directory):
    # Ana es Jefa de Turno y de Mantenimiento: su chat sale una sola vez
    assert directory.chat_ids_for({Role.SHIFT_SUPERVISOR, Role.MAINTENANCE}) == {1, 2}


def test_role_nobody_has_gives_no_chats(directory):
    assert directory.chat_ids_for({Role.LOGISTICS}) == set()


def test_missing_file_raises(tmp_path):
    with pytest.raises(UserDirectoryError):
        JsonUserDirectory(tmp_path / "no-existe.json")


def test_invalid_json_raises(tmp_path):
    path = tmp_path / "usuarios.json"
    path.write_text("{esto no es json", encoding="utf-8")
    with pytest.raises(UserDirectoryError):
        JsonUserDirectory(path)


@pytest.mark.parametrize(
    "content",
    [
        [{"chat_id": 1, "rol": "jefe_turno"}],  # lista sin la clave "usuarios"
        {"usuarios": [{"nombre": "Ana", "rol": "jefe_turno"}]},  # sin chat_id
        {"usuarios": [{"nombre": "Ana", "chat_id": "1", "rol": "jefe_turno"}]},  # chat_id texto
        {"usuarios": [{"nombre": "Ana", "chat_id": 1, "rol": "director"}]},  # rol desconocido
    ],
)
def test_malformed_directory_raises(tmp_path, content):
    with pytest.raises(UserDirectoryError):
        JsonUserDirectory(write_users(tmp_path, content))


def test_example_file_in_the_repo_is_valid():
    # El ejemplo del repositorio no puede quedarse desfasado respecto al formato
    directory = JsonUserDirectory(EXAMPLE_FILE)
    assert directory.chat_ids_for(set(Role))
