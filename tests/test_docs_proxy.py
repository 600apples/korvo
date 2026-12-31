"""Try-it: ``POST /call`` on the Docs server reaches every running service."""

from __future__ import annotations

import http.client
import json
import socket
from concurrent.futures import ThreadPoolExecutor

import pytest
from daffi import Router, SerdeFormat
from daffi import Service as DaffiService

from korvo import Client, Docs, Service, TCPTransport, UnixTransport
from korvo.documentation.proxy import client_transport
from korvo.protocol.envelope import encode_success
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING, describe_transport


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Echo(Service):
    service_name = "echo"

    def shout(self, text: str) -> str:
        return text.upper()

    def same(self, value: int) -> int:
        return value

    def raw(self) -> bytes:
        return b"ok\xff"

    def fail(self) -> None:
        raise RuntimeError("boom")


def dispatch_elsewhere(_frame: bytes) -> bytes:
    return encode_success("elsewhere")


dispatch_elsewhere.__name__ = "dispatch"


class Health(Service):
    service_name = "health"

    def ping(self) -> str:
        return "pong"


@pytest.fixture(autouse=True)
def clean():
    REGISTRY.clear()
    RUNNING.clear()
    yield
    REGISTRY.clear()
    RUNNING.clear()


@pytest.fixture
def started():
    """Nodes to stop at the end, last started first."""
    nodes = []
    yield nodes
    for node in reversed(nodes):
        node.stop()


@pytest.fixture
def docs_port(started):
    docs = Docs()
    port = _free_port()
    docs.serve(port=port)
    started.append(docs)
    return port


def _post(port, body, *, path="/call", **headers):
    headers = {"Content-Type": "application/json"} | {
        name.replace("_", "-"): value for name, value in headers.items()
    }
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", path, body, headers)
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


def _call(port, method, **params):
    return _post(port, json.dumps({"method": method, "params": params}))


def _start_echo(started, transport=None, **kwargs):
    service = Echo()
    service.start(transport or TCPTransport("127.0.0.1", _free_port()), **kwargs)
    started.append(service)
    return service


def test_repeated_calls_leave_every_service_reachable(started, docs_port):
    # Failed on daffi < 4.0.2, where the short-lived clients took over the
    # dispatcher entries of services that shared their connection number.
    _start_echo(started)
    health = Health()
    health_port = _free_port()
    health.start(TCPTransport("127.0.0.1", health_port))
    started.append(health)

    for _ in range(4):
        assert _call(docs_port, "echo.shout", text="hi") == (200, "HI")
        assert _call(docs_port, "health.ping") == (200, "pong")

    # Ordinary clients are not disturbed either.
    with Client.connect(TCPTransport("127.0.0.1", health_port), timeout=5) as client:
        assert _call(docs_port, "health.ping") == (200, "pong")
        assert client.service("health").ping() == "pong"


def test_parallel_calls(started, docs_port):
    _start_echo(started)
    with ThreadPoolExecutor(8) as pool:
        results = pool.map(
            lambda n: _call(docs_port, "echo.same", value=n), range(24)
        )
        assert list(results) == [(200, n) for n in range(24)]


def test_unix_service(started, docs_port, tmp_path):
    _start_echo(started, UnixTransport(tmp_path / "echo.sock"))
    assert _call(docs_port, "echo.shout", text="hi") == (200, "HI")


def test_unix_service_with_auth_token(started, docs_port, tmp_path):
    _start_echo(started, UnixTransport(tmp_path / "echo.sock"), auth_token="secret")
    assert _call(docs_port, "echo.shout", text="hi") == (200, "HI")


def test_worker_behind_router(started, docs_port):
    port = _free_port()
    router = Router()
    router.start(TCPTransport("127.0.0.1", port))
    started.append(router)
    service = Echo()
    service.connect_to_router(TCPTransport("127.0.0.1", port))
    started.append(service)
    assert _call(docs_port, "echo.shout", text="hi") == (200, "HI")


def test_worker_is_called_in_this_process(started, docs_port):
    """Also when another process hosts the same service behind the router."""
    port = _free_port()
    router = Router()
    router.start(TCPTransport("127.0.0.1", port))
    started.append(router)
    service = Echo()
    service.connect_to_router(TCPTransport("127.0.0.1", port))
    started.append(service)
    # Other settings give the copy a node of its own, as in another process.
    elsewhere = DaffiService("echo", callbacks=[dispatch_elsewhere])
    elsewhere.connect_to_router(
        TCPTransport("127.0.0.1", port), serdes=[SerdeFormat.OPAQUE]
    )
    started.append(elsewhere)
    for _ in range(6):
        assert _call(docs_port, "echo.shout", text="hi") == (200, "HI")

    with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as client:
        answers = {client.service("echo").shout("hi") for _ in range(6)}
    assert answers == {"HI", "elsewhere"}


def test_follows_services_started_and_stopped_later(started, docs_port):
    status, error = _call(docs_port, "echo.shout", text="hi")
    assert status == 404 and "not started" in error["message"]

    service = _start_echo(started)
    assert _call(docs_port, "echo.shout", text="hi") == (200, "HI")

    service.stop()
    status, error = _call(docs_port, "echo.shout", text="hi")
    assert status == 404 and "not started" in error["message"]


def test_service_errors_have_a_status(started, docs_port):
    _start_echo(started)
    status, error = _call(docs_port, "echo.same", value="x")
    assert (status, error["code"]) == (422, "VALIDATION_ERROR")
    status, error = _call(docs_port, "echo.fail")
    assert (status, error["code"], error["message"]) == (500, "EXECUTION_ERROR", "boom")
    # What the page shows.
    assert error["details"]["traceback"].rstrip().endswith("RuntimeError: boom")
    status, error = _call(docs_port, "echo.missing")
    assert (status, error["code"]) == (404, "METHOD_NOT_FOUND")


def test_values_json_has_trouble_with(started, docs_port):
    _start_echo(started)
    assert _call(docs_port, "echo.same", value=2**64 - 1) == (200, 2**64 - 1)
    assert _call(docs_port, "echo.raw") == (200, "ok\\xff")
    status, _ = _post(
        docs_port, r'{"method": "echo.shout", "params": {"text": "\ud800"}}'
    )
    assert status == 400


@pytest.mark.parametrize("body", ["", "nope", "[]", "{}", '{"method": 1}', '{"method": "a.b", "params": []}'])
def test_malformed_body(docs_port, body):
    assert _post(docs_port, body)[0] == 400


def test_other_web_pages_cannot_call_services(started, docs_port):
    _start_echo(started)
    body = json.dumps({"method": "echo.shout", "params": {"text": "hi"}})
    # What a page may send without asking the browser for permission first.
    assert _post(docs_port, body, Content_Type="text/plain")[0] == 415
    # A page whose own domain resolves to this machine.
    assert _post(docs_port, body, Host=f"evil.example:{docs_port}")[0] == 403
    assert _post(docs_port, body, Host=f"localhost:{docs_port}") == (200, "HI")


def test_only_call_accepts_posts(docs_port):
    assert _post(docs_port, "{}", path="/docs")[0] == 404


def test_client_transport_rewrites_wildcard_host():
    connect = client_transport(TCPTransport("0.0.0.0", 5555))
    assert (connect.host, connect.port) == ("127.0.0.1", 5555)


def test_describe_unix():
    endpoint = describe_transport(
        "files", mode="service", transport=UnixTransport("/tmp/korvo-test.sock")
    )
    assert endpoint.transport_kind == "unix"
    assert endpoint.path == "/tmp/korvo-test.sock"
