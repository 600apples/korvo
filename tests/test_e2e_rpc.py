"""End-to-end RPC over Daffi loopback (sync Daffi)."""

from __future__ import annotations

import socket
import time

import pytest
from pydantic import BaseModel

from korvo import Client, RemoteValidationError, Service, TCPTransport
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class User(BaseModel):
    id: int
    name: str


class CreateUser(BaseModel):
    name: str
    email: str


class UserService(Service):
    service_name = "users"

    def __init__(self) -> None:
        self._users: dict[int, User] = {}
        self._next_id = 1

    def get_user(self, user_id: int) -> User:
        return self._users[user_id]

    async def create_user(self, data: CreateUser) -> User:
        user = User(id=self._next_id, name=data.name)
        self._users[user.id] = user
        self._next_id += 1
        return user


@pytest.fixture(autouse=True)
def clean_registry():
    REGISTRY.clear()
    RUNNING.clear()
    yield
    REGISTRY.clear()
    RUNNING.clear()


def test_independent_service_rpc():
    port = _free_port()
    service = UserService()
    service.start(TCPTransport("127.0.0.1", port))

    time.sleep(0.2)

    client = Client.connect(TCPTransport("127.0.0.1", port), timeout=5.0)
    try:
        created = client.service("users").create_user(
            CreateUser(name="Ada", email="ada@example.com")
        )
        assert created == {"id": 1, "name": "Ada"}

        fetched = client.service("users").get_user(1)
        assert fetched == {"id": 1, "name": "Ada"}

        with pytest.raises(RemoteValidationError):
            client.service("users").get_user("bad")
    finally:
        client.close()
        service.stop()
