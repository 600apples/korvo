"""TLS services, routers, Docs proxy, and certificate trust checks."""

from __future__ import annotations

import shutil

import pytest
from daffi import _service as daffi_nodes

from helpers import docs_call, docs_schema, free_port
from korvo import Client, Docs, Router, Service, TCPTransport
from korvo.documentation.proxy import client_transport
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING

OPENSSL = shutil.which("openssl")
pytestmark = pytest.mark.skipif(OPENSSL is None, reason="openssl CLI not available")


class Echo(Service):
    service_name = "echo"

    def shout(self, text: str) -> str:
        return text.upper()

    def add(self, a: int, b: int) -> int:
        return a + b


class Health(Service):
    service_name = "health"

    def ping(self) -> str:
        return "pong"


def _server(port: int, cert: str, key: str) -> TCPTransport:
    return TCPTransport("127.0.0.1", port, tls=True, cert=cert, key=key)


def _client(port: int, ca: str, **kwargs) -> TCPTransport:
    return TCPTransport("127.0.0.1", port, tls=True, ca=ca, **kwargs)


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


@pytest.fixture
def tls_echo(started, tls_certs):
    cert, key = tls_certs["good"]
    port = free_port()
    service = Echo()
    service.start(_server(port, cert, key))
    started.append(service)
    return port, cert


# ── standalone service ────────────────────────────────────────────────────────


def test_tls_round_trip(tls_echo):
    port, ca = tls_echo
    with Client.connect(_client(port, ca), timeout=5) as client:
        assert client.service("echo").shout("hi") == "HI"
        assert client.service("echo").add(20, 22) == 42


def test_tls_verify_false_accepts_self_signed(tls_echo):
    port, _ = tls_echo
    transport = TCPTransport("127.0.0.1", port, tls=True, verify=False)
    with Client.connect(transport, timeout=5) as client:
        assert client.service("echo").add(2, 3) == 5


def test_tls_without_ca_rejects_self_signed(tls_echo):
    port, _ = tls_echo
    with pytest.raises(Exception):
        Client.connect(TCPTransport("127.0.0.1", port, tls=True), timeout=5)


def test_tls_rejects_untrusted_ca(tls_echo, tls_certs):
    port, _ = tls_echo
    other_ca = tls_certs["other"][0]
    with pytest.raises(Exception):
        Client.connect(_client(port, other_ca), timeout=5)


def test_tls_rejects_wrong_hostname(started, tls_certs):
    cert, key = tls_certs["wrong_host"]
    port = free_port()
    service = Echo()
    service.start(_server(port, cert, key))
    started.append(service)

    with pytest.raises(Exception):
        # SAN is only not-this-host.example; connecting to 127.0.0.1 must fail.
        Client.connect(_client(port, cert), timeout=5)


def test_plaintext_client_cannot_speak_tls(tls_echo):
    port, _ = tls_echo
    with pytest.raises(Exception):
        Client.connect(TCPTransport("127.0.0.1", port), timeout=5)


def test_services_share_tls_transport(started, tls_certs):
    cert, key = tls_certs["good"]
    port = free_port()
    transport = _server(port, cert, key)
    echo, health = Echo(), Health()
    echo.start(transport)
    health.start(TCPTransport("127.0.0.1", port, tls=True, cert=cert, key=key))
    started.extend([echo, health])
    assert echo._transport is health._transport

    with Client.connect(_client(port, cert), timeout=5) as client:
        assert client.service("echo").shout("a") == "A"
        assert client.service("health").ping() == "pong"


def test_conflicting_tls_settings_refused(started, tls_certs, tmp_path):
    cert, key = tls_certs["good"]
    other_cert, other_key = tls_certs["other"]
    port = free_port()
    echo = Echo()
    echo.start(_server(port, cert, key))
    started.append(echo)

    health = Health()
    with pytest.raises(ValueError, match="different"):
        health.start(_server(port, other_cert, other_key))
    health.stop()


# ── router ────────────────────────────────────────────────────────────────────


def test_tls_router_worker_and_client(started, tls_certs):
    cert, key = tls_certs["good"]
    port = free_port()
    router = Router()
    router.start(_server(port, cert, key))
    started.append(router)

    echo = Echo()
    echo.connect_to_router(_client(port, cert))
    started.append(echo)

    with Client.connect(_client(port, cert), timeout=5) as client:
        assert client.service("echo").shout("tls") == "TLS"
        assert client.service("echo").add(1, 2) == 3


def test_tls_router_rejects_plaintext_worker(started, tls_certs):
    cert, key = tls_certs["good"]
    port = free_port()
    router = Router()
    router.start(_server(port, cert, key))
    started.append(router)

    echo = Echo()
    with pytest.raises(Exception):
        echo.connect_to_router(TCPTransport("127.0.0.1", port))
    echo.stop()


# ── Docs proxy ────────────────────────────────────────────────────────────────


def test_docs_try_it_over_tls_service(tls_echo, docs_port):
    port, ca = tls_echo
    assert docs_call(docs_port, "echo.shout", text="docs") == (200, "DOCS")
    assert docs_call(docs_port, "echo.add", a=4, b=5) == (200, 9)

    endpoint = docs_schema(docs_port)["services"]["echo"]["endpoint"]
    assert endpoint["tls"] is True
    assert endpoint["port"] == port
    assert "(tls)" in endpoint["transport_summary"]


def test_docs_try_it_over_tls_router(started, docs_port, tls_certs):
    cert, key = tls_certs["good"]
    port = free_port()
    router = Router()
    router.start(_server(port, cert, key))
    started.append(router)

    echo = Echo()
    echo.connect_to_router(_client(port, cert))
    started.append(echo)

    assert docs_call(docs_port, "echo.shout", text="proxy") == (200, "PROXY")
    services = docs_schema(docs_port)["services"]
    assert services["echo"]["endpoint"]["mode"] == "worker"
    assert services["echo"]["endpoint"]["tls"] is True


def test_docs_schema_marks_tls_on_local_service(tls_echo):
    schema = Docs().schema()
    assert schema["services"]["echo"]["endpoint"]["tls"] is True


def test_client_transport_keeps_tls_flags(tls_certs):
    cert, key = tls_certs["good"]
    listen = TCPTransport("0.0.0.0", 5555, tls=True, cert=cert, key=key)
    connect = client_transport(listen, mode="service")
    assert (connect.host, connect.port) == ("127.0.0.1", 5555)
    assert connect.tls is True
    assert connect.verify is False  # Docs talks to a local listener
    assert connect.cert == cert and connect.key == key

    worker = TCPTransport("127.0.0.1", 5555, tls=True, ca=cert)
    connect_worker = client_transport(worker, mode="worker")
    assert connect_worker.tls is True
    assert connect_worker.ca == cert
    assert connect_worker.verify is True
