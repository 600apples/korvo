"""Services started on the same address share one Daffi node."""

from __future__ import annotations

import socket
import time

import pytest
from daffi import Router

from korvo import Client, RemoteMethodNotFoundError, Service, TCPTransport, UnixTransport
from korvo.documentation.proxy import call_service
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING
from korvo.transports import shared


class Users(Service):
    service_name = "users"

    def __init__(self) -> None:
        self.seen: list[str] = []

    def get(self, user_id: int) -> int:
        return user_id

    def on_client_connect(self, name: str) -> None:
        self.seen.append(name)
        raise RuntimeError("must not hide the event from other services")


class Health(Service):
    service_name = "health"

    def __init__(self) -> None:
        self.seen: list[str] = []

    def ping(self) -> str:
        return "pong"

    async def on_client_connect(self, name: str) -> None:
        self.seen.append(name)


@pytest.fixture
def address():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return "127.0.0.1", sock.getsockname()[1]


@pytest.fixture
def services():
    REGISTRY.clear()
    RUNNING.clear()
    pair = Users(), Health()
    yield pair
    for service in pair:
        service.stop()
    assert shared._nodes == []
    REGISTRY.clear()
    RUNNING.clear()


def _wait(condition):
    deadline = time.monotonic() + 3
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert condition()


def test_same_transport_object(services, address):
    users, health = services
    transport = TCPTransport(*address)
    users.start(transport)
    health.start(transport)
    assert users._transport is health._transport

    with Client.connect(TCPTransport(*address), timeout=5) as client:
        assert client.service("users").get(7) == 7
        assert client.service("health").ping() == "pong"
    # The Docs reach both too.
    assert call_service(RUNNING, "users.get", {"user_id": 7}) == (200, 7)
    assert call_service(RUNNING, "health.ping", {}) == (200, "pong")


def test_equal_address(services, address):
    users, health = services
    users.start(TCPTransport(*address))
    health.start(TCPTransport(*address))
    assert users._transport is health._transport


def test_same_unix_path(services, tmp_path):
    users, health = services
    users.start(UnixTransport(tmp_path / "korvo.sock"))
    health.start(UnixTransport(tmp_path / "korvo.sock"))
    assert call_service(RUNNING, "users.get", {"user_id": 7}) == (200, 7)
    assert call_service(RUNNING, "health.ping", {}) == (200, "pong")


def test_other_address_gets_its_own_node(services, address, tmp_path):
    users, health = services
    users.start(TCPTransport(*address))
    health.start(UnixTransport(tmp_path / "korvo.sock"))
    assert users._transport is not health._transport


def test_node_runs_until_the_last_service_stops(services, address):
    users, health = services
    transport = TCPTransport(*address)
    users.start(transport)
    health.start(transport)

    users.stop()
    with Client.connect(TCPTransport(*address), timeout=5) as client:
        assert client.service("health").ping() == "pong"
        with pytest.raises(RemoteMethodNotFoundError):
            client.service("users").get(7)

    health.stop()
    with socket.socket() as sock:
        assert sock.connect_ex(address) != 0

    # The address can be used again.
    replacement = Health()
    replacement.start(transport)
    assert call_service(RUNNING, "health.ping", {}) == (200, "pong")
    replacement.stop()


def test_dead_node_is_not_joined(services, address):
    users, health = services
    users.start(TCPTransport(*address))
    users._transport.stop()  # as Ctrl-C does
    health.start(TCPTransport(*address))
    assert call_service(RUNNING, "health.ping", {}) == (200, "pong")


def test_every_service_gets_membership_events(services, address):
    users, health = services
    transport = TCPTransport(*address)
    users.start(transport)
    health.start(transport)
    with Client.connect(TCPTransport(*address), app_name="first", timeout=5):
        _wait(lambda: "first" in users.seen and "first" in health.seen)

    users.stop()
    with Client.connect(TCPTransport(*address), app_name="second", timeout=5):
        _wait(lambda: "second" in health.seen)
    assert "second" not in users.seen


def test_conflicting_settings_are_refused(services, tmp_path):
    users, health = services
    path = tmp_path / "korvo.sock"
    users.start(UnixTransport(path), app_name="node", workers=2)

    with pytest.raises(ValueError, match="different auth_token"):
        health.start(UnixTransport(path), auth_token="secret")
    with pytest.raises(ValueError, match="different app_name"):
        health.start(UnixTransport(path), app_name="other")
    with pytest.raises(ValueError, match="different verify"):
        health.start(UnixTransport(path, verify=False))

    # Equal settings are fine, and so is not mentioning them.
    health.start(UnixTransport(path), app_name="node", workers=2)
    assert users._transport is health._transport


def test_workers_share_a_router_connection(services, address):
    users, health = services
    router = Router(transport=TCPTransport(*address))
    router.start()
    try:
        users.connect_to_router(TCPTransport(*address))
        health.connect_to_router(TCPTransport(*address))
        assert users._transport is health._transport
        assert call_service(RUNNING, "users.get", {"user_id": 7}) == (200, 7)
        assert call_service(RUNNING, "health.ping", {}) == (200, "pong")

        # A router accepts several connections, so another name is no conflict.
        health.stop()
        named = Health()
        named.connect_to_router(TCPTransport(*address), app_name="named")
        assert named._transport is not users._transport
        assert call_service(RUNNING, "health.ping", {}) == (200, "pong")
        named.stop()
    finally:
        users.stop()
        health.stop()
        router.stop()
