"""Routing when several services expose the same method name."""

from __future__ import annotations

import subprocess
import sys

import pytest
from daffi import _service as daffi_nodes

from helpers import docs_call, docs_schema, free_port, free_ports
from korvo import Client, Docs, RemoteMethodNotFoundError, Router, Service, TCPTransport
from korvo.documentation.proxy import call_service
from korvo.dispatcher import DISPATCHER, SCHEMA_METHOD
from korvo.protocol.envelope import decode_response, encode_request
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING

WORKER = """
import sys
from korvo import Service, TCPTransport

class Left(Service):
    service_name = "left"
    def ping(self) -> str:
        return "left-pong"
    def add(self, a: int, b: int = 0) -> int:
        return a + b

class Right(Service):
    service_name = "right"
    def ping(self) -> str:
        return "right-pong"
    def add(self, a: int, b: int = 0) -> str:
        return f"{a}+{b}"

port = int(sys.argv[1])
for cls in (Left, Right):
    if cls.service_name in sys.argv[2:]:
        cls().connect_to_router(TCPTransport("127.0.0.1", port))
print("ready", flush=True)
for line in sys.stdin:
    break
"""


class Alpha(Service):
    service_name = "alpha"

    def ping(self) -> str:
        return "alpha"

    def echo(self, text: str) -> str:
        return f"alpha:{text}"


class Beta(Service):
    service_name = "beta"

    def ping(self) -> str:
        return "beta"

    def echo(self, text: str) -> str:
        return f"beta:{text}"


class Gamma(Service):
    service_name = "gamma"

    async def ping(self) -> str:
        return "gamma-async"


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
def workers():
    procs: list[subprocess.Popen] = []
    yield procs
    for proc in procs:
        proc.kill()
        proc.communicate()


def _spawn(workers, port: int, *services: str) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, "-c", WORKER, str(port), *services],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    workers.append(proc)
    assert proc.stdout.readline() == "ready\n"
    return proc


def test_same_method_name_on_standalone_services(started):
    # Each service answers on its own address only, also in one process.
    a, b = free_ports(2)
    alpha, beta = Alpha(), Beta()
    alpha.start(TCPTransport("127.0.0.1", a))
    beta.start(TCPTransport("127.0.0.1", b))
    started.extend([alpha, beta])

    with Client.connect(TCPTransport("127.0.0.1", a), timeout=5) as client:
        assert client.service("alpha").ping() == "alpha"
        assert client.service("alpha").echo("x") == "alpha:x"
        with pytest.raises(RemoteMethodNotFoundError, match="'beta' is not connected"):
            client.service("beta").ping()

    with Client.connect(TCPTransport("127.0.0.1", b), timeout=5) as client:
        assert client.service("beta").ping() == "beta"
        assert client.service("beta").echo("y") == "beta:y"
        with pytest.raises(RemoteMethodNotFoundError, match="'alpha' is not connected"):
            client.service("alpha").ping()


def test_same_method_name_on_shared_transport(started):
    port = free_port()
    transport = TCPTransport("127.0.0.1", port)
    alpha, beta = Alpha(), Beta()
    alpha.start(transport)
    beta.start(transport)
    started.extend([alpha, beta])

    with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as client:
        assert client.service("alpha").ping() == "alpha"
        assert client.service("beta").ping() == "beta"
        assert client.service("alpha").echo("z") == "alpha:z"
        assert client.service("beta").echo("z") == "beta:z"


def test_docs_proxy_disambiguates_by_service_name(started, docs_port):
    port = free_port()
    transport = TCPTransport("127.0.0.1", port)
    alpha, beta, gamma = Alpha(), Beta(), Gamma()
    alpha.start(transport)
    beta.start(transport)
    gamma.start(transport)
    started.extend([alpha, beta, gamma])

    assert docs_call(docs_port, "alpha.ping") == (200, "alpha")
    assert docs_call(docs_port, "beta.ping") == (200, "beta")
    assert docs_call(docs_port, "gamma.ping") == (200, "gamma-async")
    assert docs_call(docs_port, "alpha.echo", text="hi") == (200, "alpha:hi")
    assert docs_call(docs_port, "beta.echo", text="hi") == (200, "beta:hi")

    services = docs_schema(docs_port)["services"]
    assert sorted(services) == ["alpha", "beta", "gamma"]
    for name in ("alpha", "beta", "gamma"):
        assert "ping" in services[name]["methods"]


def test_same_method_name_behind_one_router(started, workers):
    port = free_port()
    router = Router()
    router.start(TCPTransport("127.0.0.1", port))
    started.append(router)
    _spawn(workers, port, "left", "right")

    with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as client:
        assert client.service("left").ping() == "left-pong"
        assert client.service("right").ping() == "right-pong"
        assert client.service("left").add(1, 2) == 3
        assert client.service("right").add(1, 2) == "1+2"


def test_docs_proxy_same_method_behind_router(started, docs_port, workers):
    port = free_port()
    router = Router()
    router.start(TCPTransport("127.0.0.1", port))
    started.append(router)
    _spawn(workers, port, "left", "right")

    assert docs_call(docs_port, "left.ping") == (200, "left-pong")
    assert docs_call(docs_port, "right.ping") == (200, "right-pong")
    assert docs_call(docs_port, "left.add", a=2, b=3) == (200, 5)
    assert docs_call(docs_port, "right.add", a=2, b=3) == (200, "2+3")


def test_same_method_across_two_routers(started, docs_port, workers):
    left_port, right_port = free_ports(2)
    first, second = Router(), Router()
    first.start(TCPTransport("127.0.0.1", left_port))
    second.start(TCPTransport("127.0.0.1", right_port))
    started.extend([first, second])

    _spawn(workers, left_port, "left")
    _spawn(workers, right_port, "right")

    assert docs_call(docs_port, "left.ping") == (200, "left-pong")
    assert docs_call(docs_port, "right.ping") == (200, "right-pong")

    with Client.connect(TCPTransport("127.0.0.1", left_port), timeout=5) as client:
        assert client.service("left").ping() == "left-pong"
        with pytest.raises(RemoteMethodNotFoundError):
            client.service("right").ping()


def test_dispatcher_uses_qualified_names(started):
    port = free_port()
    alpha, beta = Alpha(), Beta()
    alpha.start(TCPTransport("127.0.0.1", port))
    beta.start(TCPTransport("127.0.0.1", port))
    started.extend([alpha, beta])

    def invoke(qualified: str) -> object:
        ok, body = decode_response(
            DISPATCHER.dispatch(encode_request(qualified, (), {}))
        )
        assert ok, body
        return body

    assert invoke("alpha.ping") == "alpha"
    assert invoke("beta.ping") == "beta"
    assert REGISTRY.get_method("alpha.ping") is not None
    assert REGISTRY.get_method("beta.ping") is not None
    assert REGISTRY.get_method("ping") is None


def test_schema_method_is_per_service(started):
    port = free_port()
    alpha, beta = Alpha(), Beta()
    alpha.start(TCPTransport("127.0.0.1", port))
    beta.start(TCPTransport("127.0.0.1", port))
    started.extend([alpha, beta])

    for name in ("alpha", "beta"):
        ok, body = decode_response(
            DISPATCHER.dispatch(
                encode_request(f"{name}.{SCHEMA_METHOD}", (), {})
            )
        )
        assert ok
        assert body["name"] == name
        assert "ping" in body["methods"]
        assert "echo" in body["methods"]


def test_call_service_helper_disambiguates(started):
    port = free_port()
    alpha, beta = Alpha(), Beta()
    alpha.start(TCPTransport("127.0.0.1", port))
    beta.start(TCPTransport("127.0.0.1", port))
    started.extend([alpha, beta])

    assert call_service(RUNNING, "alpha.ping", {}) == (200, "alpha")
    assert call_service(RUNNING, "beta.ping", {}) == (200, "beta")
    assert call_service(RUNNING, "alpha.echo", {"text": "q"}) == (200, "alpha:q")


def test_unknown_service_does_not_fall_through_to_another(started, docs_port):
    port = free_port()
    alpha = Alpha()
    alpha.start(TCPTransport("127.0.0.1", port))
    started.append(alpha)

    status, error = docs_call(docs_port, "beta.ping")
    assert status == 404
    assert "beta" in error["message"]


def test_replicas_of_same_service_share_method_name(started, workers):
    port = free_port()
    router = Router()
    router.start(TCPTransport("127.0.0.1", port))
    started.append(router)

    first = _spawn(workers, port, "left")
    second = _spawn(workers, port, "left")
    pids = {first.pid, second.pid}

    # Method name is the same; routing is by service, replicas take turns at
    # the daffi layer. Both must answer the same RPC contract.
    with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as client:
        answers = {client.service("left").ping() for _ in range(8)}
    assert answers == {"left-pong"}
    assert len(pids) == 2
