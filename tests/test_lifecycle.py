"""Creating, starting, stopping and restarting services."""

from __future__ import annotations

import socket

import pytest

from korvo import Client, Docs, Service, TCPTransport
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING


class Counter(Service):
    service_name = "counter"

    def __init__(self, start: int, *, step: int = 1) -> None:
        self._value = start
        self._step = step

    def next(self) -> int:
        self._value += self._step
        return self._value


class CallsSuper(Counter):
    service_name = "calls_super"

    def __init__(self) -> None:
        Service.__init__(self)
        super().__init__(0)


@pytest.fixture(autouse=True)
def clean():
    REGISTRY.clear()
    RUNNING.clear()
    yield
    assert REGISTRY.list_services() == [] and RUNNING.list() == []


@pytest.fixture
def ports():
    with socket.socket() as one, socket.socket() as two:
        one.bind(("127.0.0.1", 0))
        two.bind(("127.0.0.1", 0))
        return one.getsockname()[1], two.getsockname()[1]


def _next(port: int, name: str = "counter") -> int:
    with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as client:
        return client.service(name).next()


def test_init_arguments_without_super(ports):
    service = Counter(10, step=5)
    assert service.mode is None
    service.start(TCPTransport("127.0.0.1", ports[0]))
    try:
        assert _next(ports[0]) == 15
    finally:
        service.stop()


def test_calling_super_still_works(ports):
    service = CallsSuper()
    service.start(TCPTransport("127.0.0.1", ports[0]))
    try:
        assert _next(ports[0], "calls_super") == 1
    finally:
        service.stop()


def test_restart_keeps_state(ports):
    service = Counter(0)
    for expected in (1, 2):
        service.start(TCPTransport("127.0.0.1", ports[0]))
        assert _next(ports[0]) == expected
        service.stop()
    service.stop()  # does nothing


def test_only_started_services_are_in_the_docs(ports):
    service = Counter(0)
    assert Docs().schema()["services"] == {}
    service.start(TCPTransport("127.0.0.1", ports[0]))
    assert list(Docs().schema()["services"]) == ["counter"]
    service.stop()
    assert Docs().schema()["services"] == {}


def test_failed_start_can_be_retried(ports):
    service = Counter(0)
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", ports[0]))
        busy.listen()
        with pytest.raises(Exception, match="Address|InUse|occupied"):
            service.start(TCPTransport("127.0.0.1", ports[0]))
    assert REGISTRY.list_services() == []
    service.start(TCPTransport("127.0.0.1", ports[0]))
    assert _next(ports[0]) == 1
    service.stop()


def test_same_name_is_refused_and_leaves_the_first_running(ports):
    first, second = Counter(0), Counter(100)
    first.start(TCPTransport("127.0.0.1", ports[0]))
    with pytest.raises(ValueError, match="'counter' is already started"):
        second.start(TCPTransport("127.0.0.1", ports[1]))
    second.stop()
    assert _next(ports[0]) == 1

    # Unless the first one's node is gone. Stopping it later is harmless.
    first._transport.stop()
    second.start(TCPTransport("127.0.0.1", ports[1]))
    first.stop()
    assert _next(ports[1]) == 101
    second.stop()
