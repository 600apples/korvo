"""ServiceGroup starts, joins and stops several services at once."""

from __future__ import annotations

import socket
import threading

import pytest
from daffi import Router

from korvo import Client, Service, ServiceGroup, TCPTransport
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING
from korvo.transports import shared


class Users(Service):
    service_name = "users"

    def get(self, user_id: int) -> int:
        return user_id


class Health(Service):
    service_name = "health"

    def ping(self) -> str:
        return "pong"


@pytest.fixture
def address():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return "127.0.0.1", sock.getsockname()[1]


@pytest.fixture
def group():
    REGISTRY.clear()
    RUNNING.clear()
    group = ServiceGroup(Users(), Health())
    yield group
    group.stop()
    assert shared._nodes == []
    REGISTRY.clear()
    RUNNING.clear()


def _join_in_thread(group):
    errors = []

    def run():
        try:
            group.join()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, errors


def test_start_join_stop(group, address):
    group.start(TCPTransport(*address), app_name="node")
    users, health = group.services
    assert users._transport is health._transport
    assert users._transport.app_name == "node"

    with Client.connect(TCPTransport(*address), timeout=5) as client:
        assert client.service("users").get(7) == 7
        assert client.service("health").ping() == "pong"

    thread, errors = _join_in_thread(group)
    thread.join(0.3)
    assert thread.is_alive()

    group.stop()
    thread.join(5)
    assert not thread.is_alive()
    assert errors == []
    with socket.socket() as sock:
        assert sock.connect_ex(address) != 0


def test_join_waits_for_separate_transports(group, address):
    users, health = group.services
    users.start(TCPTransport(*address))
    health.start(TCPTransport("127.0.0.1", 0))

    thread, errors = _join_in_thread(group)
    users.stop()
    thread.join(0.3)
    assert thread.is_alive()

    group.stop()
    thread.join(5)
    assert not thread.is_alive()
    assert errors == []


def test_connect_to_router(group, address):
    router = Router(transport=TCPTransport(*address))
    router.start()
    try:
        assert group.connect_to_router(TCPTransport(*address)) is not None
        users, health = group.services
        assert users._transport is health._transport
        with Client.connect(TCPTransport(*address), timeout=5) as client:
            assert client.service("users").get(7) == 7
            assert client.service("health").ping() == "pong"
    finally:
        group.stop()
        router.stop()


def test_start_is_refused_before_starting_any(group, address):
    users, health = group.services
    health.start(TCPTransport(*address))
    with pytest.raises(RuntimeError, match="Already running: health"):
        group.start(TCPTransport(*address))
    assert users.mode is None


def test_join_needs_a_running_service(group):
    with pytest.raises(RuntimeError, match="No service"):
        group.join()


def test_invalid_arguments(group):
    with pytest.raises(ValueError, match="at least one"):
        ServiceGroup()
    with pytest.raises(TypeError, match="Service instance"):
        ServiceGroup(Users)
    with pytest.raises(ValueError, match="Duplicate service_name 'users'"):
        ServiceGroup(*group.services, group.services[0])
