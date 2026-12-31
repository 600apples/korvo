"""Services and routers listening on several transports at once."""

from __future__ import annotations

import socket

import pytest
from daffi import _service as daffi_nodes

from helpers import docs_call, docs_schema, free_port, free_ports
from korvo import Client, Docs, Router, Service, TCPTransport, UnixTransport
from korvo.documentation.proxy import call_service
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING


class Echo(Service):
    service_name = "echo"

    def shout(self, text: str) -> str:
        return text.upper()

    def who(self) -> str:
        return self.service_name


class Alpha(Service):
    service_name = "alpha"

    def tag(self) -> str:
        return "alpha"


class Beta(Service):
    service_name = "beta"

    def tag(self) -> str:
        return "beta"


@pytest.fixture(autouse=True)
def clean():
    REGISTRY.clear()
    RUNNING.clear()
    yield
    REGISTRY.clear()
    RUNNING.clear()
    assert daffi_nodes._nodes == []


@pytest.fixture
def started():
    nodes = []
    yield nodes
    for node in reversed(nodes):
        node.stop()


@pytest.fixture
def docs_port(started):
    docs = Docs()
    port = free_port()
    docs.serve(port=port)
    started.append(docs)
    return port


def test_service_on_tcp_and_unix_is_reachable_from_both(started, tmp_path):
    port = free_port()
    path = tmp_path / "echo.sock"
    echo = Echo()
    echo.start([TCPTransport("127.0.0.1", port), UnixTransport(path)])
    started.append(echo)

    with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as tcp:
        assert tcp.service("echo").shout("hi") == "HI"
    with Client.connect(UnixTransport(path), timeout=5) as unix:
        assert unix.service("echo").who() == "echo"


def test_service_on_two_tcp_ports(started):
    a, b = free_ports(2)
    echo = Echo()
    echo.start([TCPTransport("127.0.0.1", a), TCPTransport("127.0.0.1", b)])
    started.append(echo)

    with Client.connect(TCPTransport("127.0.0.1", a), timeout=5) as left:
        assert left.service("echo").shout("a") == "A"
    with Client.connect(TCPTransport("127.0.0.1", b), timeout=5) as right:
        assert right.service("echo").shout("b") == "B"


def test_service_on_two_unix_sockets(started, tmp_path):
    first, second = tmp_path / "one.sock", tmp_path / "two.sock"
    echo = Echo()
    echo.start([UnixTransport(first), UnixTransport(second)])
    started.append(echo)

    with Client.connect(UnixTransport(first), timeout=5) as left:
        assert left.service("echo").who() == "echo"
    with Client.connect(UnixTransport(second), timeout=5) as right:
        assert right.service("echo").shout("x") == "X"


def test_three_transports_all_reach_the_service(started, tmp_path):
    a, b = free_ports(2)
    path = tmp_path / "tri.sock"
    echo = Echo()
    echo.start(
        [
            TCPTransport("127.0.0.1", a),
            TCPTransport("127.0.0.1", b),
            UnixTransport(path),
        ]
    )
    started.append(echo)

    for transport in (
        TCPTransport("127.0.0.1", a),
        TCPTransport("127.0.0.1", b),
        UnixTransport(path),
    ):
        with Client.connect(transport, timeout=5) as client:
            assert client.service("echo").shout("ok") == "OK"


def test_services_share_a_multi_transport_node(started, tmp_path):
    port = free_port()
    path = tmp_path / "shared.sock"
    transports = [TCPTransport("127.0.0.1", port), UnixTransport(path)]
    alpha, beta = Alpha(), Beta()
    alpha.start(transports)
    beta.start(list(transports))
    started.extend([alpha, beta])
    assert alpha._transport is beta._transport

    with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as tcp:
        assert tcp.service("alpha").tag() == "alpha"
        assert tcp.service("beta").tag() == "beta"
    with Client.connect(UnixTransport(path), timeout=5) as unix:
        assert unix.service("alpha").tag() == "alpha"
        assert unix.service("beta").tag() == "beta"


def test_docs_try_it_uses_primary_of_multi_transport(started, docs_port, tmp_path):
    port = free_port()
    path = tmp_path / "docs.sock"
    echo = Echo()
    echo.start([TCPTransport("127.0.0.1", port), UnixTransport(path)])
    started.append(echo)

    assert docs_call(docs_port, "echo.shout", text="docs") == (200, "DOCS")
    endpoint = docs_schema(docs_port)["services"]["echo"]["endpoint"]
    assert endpoint["transport_kind"] == "tcp"
    assert endpoint["port"] == port


def test_router_tcp_and_unix_cross_reach(started, tmp_path):
    port = free_port()
    path = tmp_path / "router.sock"
    router = Router()
    router.start([TCPTransport("127.0.0.1", port), UnixTransport(path)])
    started.append(router)

    echo = Echo()
    echo.connect_to_router(TCPTransport("127.0.0.1", port))
    started.append(echo)

    with Client.connect(UnixTransport(path), timeout=5) as client:
        assert client.service("echo").shout("cross") == "CROSS"
    with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as client:
        assert client.service("echo").who() == "echo"


def test_router_unix_worker_reachable_over_tcp(started, tmp_path):
    port = free_port()
    path = tmp_path / "worker-unix.sock"
    router = Router()
    router.start([UnixTransport(path), TCPTransport("127.0.0.1", port)])
    started.append(router)

    echo = Echo()
    echo.connect_to_router(UnixTransport(path))
    started.append(echo)

    with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as client:
        assert client.service("echo").shout("via-tcp") == "VIA-TCP"


def test_router_two_tcp_ports_share_workers(started):
    a, b = free_ports(2)
    router = Router()
    router.start([TCPTransport("127.0.0.1", a), TCPTransport("127.0.0.1", b)])
    started.append(router)

    echo = Echo()
    echo.connect_to_router(TCPTransport("127.0.0.1", a))
    started.append(echo)

    with Client.connect(TCPTransport("127.0.0.1", b), timeout=5) as client:
        assert client.service("echo").shout("shared") == "SHARED"


def test_docs_proxy_reaches_worker_behind_multi_transport_router(
    started, docs_port, tmp_path
):
    port = free_port()
    path = tmp_path / "docs-router.sock"
    router = Router()
    router.start([TCPTransport("127.0.0.1", port), UnixTransport(path)])
    started.append(router)

    echo = Echo()
    echo.connect_to_router(UnixTransport(path))
    started.append(echo)

    assert docs_call(docs_port, "echo.shout", text="proxy") == (200, "PROXY")
    services = docs_schema(docs_port)["services"]
    assert services["echo"]["endpoint"]["mode"] == "worker"


def test_stop_closes_every_listener(started, tmp_path):
    a, b = free_ports(2)
    path = tmp_path / "closing.sock"
    echo = Echo()
    echo.start(
        [
            TCPTransport("127.0.0.1", a),
            TCPTransport("127.0.0.1", b),
            UnixTransport(path),
        ]
    )
    echo.stop()

    for address in (("127.0.0.1", a), ("127.0.0.1", b)):
        with socket.socket() as sock:
            assert sock.connect_ex(address) != 0
    with pytest.raises(Exception):
        Client.connect(UnixTransport(path), timeout=1)


def test_partial_transport_mismatch_refuses_to_share_node(started, tmp_path):
    port = free_port()
    path = tmp_path / "mismatch.sock"
    alpha = Alpha()
    alpha.start([TCPTransport("127.0.0.1", port), UnixTransport(path)])
    started.append(alpha)

    beta = Beta()
    with pytest.raises(ValueError, match="different transport"):
        beta.start(TCPTransport("127.0.0.1", port))
    beta.stop()


def test_call_service_helper_on_multi_transport(started, tmp_path):
    port = free_port()
    path = tmp_path / "helper.sock"
    echo = Echo()
    echo.start([TCPTransport("127.0.0.1", port), UnixTransport(path)])
    started.append(echo)
    assert call_service(RUNNING, "echo.shout", {"text": "ok"}) == (200, "OK")


def test_docs_schema_lists_multi_transport_local_service(started, tmp_path):
    port = free_port()
    path = tmp_path / "schema.sock"
    echo = Echo()
    echo.start([TCPTransport("127.0.0.1", port), UnixTransport(path)])
    started.append(echo)

    schema = Docs().schema()
    assert list(schema["services"]) == ["echo"]
    assert schema["services"]["echo"]["endpoint"]["port"] == port
