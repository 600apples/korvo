"""Services in separate processes behind one router, and its Docs."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

from korvo import (
    Client,
    Docs,
    RemoteExecutionError,
    RemoteMethodNotFoundError,
    Router,
    Service,
    TCPTransport,
)
from korvo.documentation import proxy
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING

# A microservice: hosts the services named on the command line. Commands come
# in on stdin, one per line, and each is answered with a line.
WORKER = """
import os, sys, time
from korvo import Service, TCPTransport

def make(name):
    class Demo(Service):
        '''Demo service.

        With **details**.
        '''
        service_name = name
        def pid(self) -> int:
            '''Process id.'''
            return os.getpid()
        def add(self, a: int, b: int = 1) -> int:
            return a + b
        def fail(self) -> None:
            raise RuntimeError("boom")
        def sleep(self, seconds: float) -> None:
            time.sleep(seconds)
    return Demo()

services = {name: make(name) for name in sys.argv[2:]}
for service in services.values():
    service.connect_to_router(TCPTransport("127.0.0.1", int(sys.argv[1])))
print("ready", flush=True)
for line in sys.stdin:
    services[line.strip()].stop()
    print("stopped", flush=True)
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Network:
    """A router in this process and services in others."""

    def __init__(self) -> None:
        self.port = _free_port()
        self.router = Router()
        self.router.start(TCPTransport("127.0.0.1", self.port))
        self.workers: list[subprocess.Popen] = []

    def spawn(self, *services: str) -> subprocess.Popen:
        worker = subprocess.Popen(
            [sys.executable, "-c", WORKER, str(self.port), *services],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.workers.append(worker)
        assert worker.stdout.readline() == "ready\n"
        return worker

    def client(self) -> Client:
        return Client.connect(TCPTransport("127.0.0.1", self.port), timeout=5)

    def close(self) -> None:
        for worker in self.workers:
            worker.kill()
            worker.communicate()
        self.router.stop()


@pytest.fixture
def network():
    REGISTRY.clear()
    RUNNING.clear()
    network = Network()
    yield network
    network.close()
    assert RUNNING.routers() == []
    REGISTRY.clear()
    RUNNING.clear()


@pytest.fixture
def docs_url(network):
    docs = Docs(title="Router")
    yield docs.serve(port=_free_port()).removesuffix("/docs")
    docs.stop()


def _get(url):
    with urllib.request.urlopen(url, timeout=15) as response:
        return json.loads(response.read())


def _call(url, method, **params):
    request = urllib.request.Request(
        f"{url}/call",
        json.dumps({"method": method, "params": params}).encode(),
        {"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_calls_reach_the_process_that_hosts_the_service(network):
    users, orders = network.spawn("users"), network.spawn("orders", "stock")
    with network.client() as client:
        for _ in range(6):
            assert client.service("users").pid() == users.pid
            assert client.service("orders").pid() == orders.pid
            assert client.service("stock").pid() == orders.pid


def test_replicas_take_turns(network):
    pids = {network.spawn("users").pid, network.spawn("users").pid}
    network.spawn("orders")
    with network.client() as client:
        assert {client.service("users").pid() for _ in range(6)} == pids


def test_connected_client_follows_services(network):
    with network.client() as client:
        with pytest.raises(RemoteMethodNotFoundError, match="'users' is not connected"):
            client.service("users").pid()
        first = network.spawn("users", "orders")
        second = network.spawn("users")

        # Only withdrawn by the first process, which stays connected.
        first.stdin.write("users\n")
        first.stdin.flush()
        assert first.stdout.readline() == "stopped\n"
        assert {client.service("users").pid() for _ in range(6)} == {second.pid}
        assert client.service("orders").pid() == first.pid


def test_client_next_to_a_service_takes_no_calls(network):
    class Local(Service):
        service_name = "local"

        def ping(self) -> str:
            return "pong"

    local = Local()
    local.connect_to_router(TCPTransport("127.0.0.1", network.port))
    try:
        with network.client() as client, network.client() as other:
            assert client.service("local").ping() == "pong"
            members = proxy.daffi_transport.get_available_members(
                other._conn.client._conn_num
            )
            offering = [m["name"] for m in members if m.get("methods")]
            assert offering == [local._app_name]
    finally:
        local.stop()


def test_docs_show_every_connected_service(network, docs_url):
    assert _get(f"{docs_url}/schema.json")["services"] == {}

    network.spawn("users")
    network.spawn("users")
    network.spawn("orders", "stock")
    services = _get(f"{docs_url}/schema.json")["services"]
    assert sorted(services) == ["orders", "stock", "users"]

    users = services["users"]
    assert users["summary"] == "Demo service."
    assert "<strong>details</strong>" in users["description_html"]
    assert sorted(users["methods"]) == ["add", "fail", "pid", "sleep"]
    assert users["methods"]["pid"]["summary"] == "Process id."
    parameters = users["methods"]["add"]["parameters"]
    assert [(p["name"], p["type"], p["required"]) for p in parameters] == [
        ("a", "int", True),
        ("b", "int", False),
    ]
    endpoint = users["endpoint"]
    assert (endpoint["mode"], endpoint["transport_kind"]) == ("worker", "tcp")
    assert (endpoint["host"], endpoint["port"]) == ("127.0.0.1", network.port)


def test_docs_call_connected_services(network, docs_url):
    users, orders = network.spawn("users"), network.spawn("orders")
    for _ in range(3):
        assert _call(docs_url, "users.pid") == (200, users.pid)
        assert _call(docs_url, "orders.pid") == (200, orders.pid)
    assert _call(docs_url, "users.add", a=1, b=2) == (200, 3)
    assert _call(docs_url, "users.add", a="x")[0] == 422

    status, error = _call(docs_url, "users.fail")
    assert status == 500
    assert error["details"]["traceback"].rstrip().endswith("RuntimeError: boom")

    assert _call(docs_url, "users.missing")[0] == 404
    status, error = _call(docs_url, "missing.pid")
    assert status == 404 and "'missing' is not started" in error["message"]


def test_docs_show_a_busy_service_without_methods(network, docs_url, monkeypatch):
    monkeypatch.setattr(proxy, "_SCHEMA_TIMEOUT", 0.3)
    network.spawn("users")
    network.spawn("orders")
    with network.client() as client:
        # Services handle one call at a time unless given more workers.
        rpc = client._conn.rpc_nowait(serde=proxy.daffi_transport.SerdeFormat.OPAQUE)
        frame = proxy.encode_request("users.sleep", (2.0,), {})
        getattr(rpc, "dispatch:users")(frame)
        services = _get(f"{docs_url}/schema.json")["services"]
    assert services["users"]["methods"] == {}
    assert "Could not read" in services["users"]["summary"]
    assert services["orders"]["methods"]


def test_stopped_router_is_forgotten(network, docs_url):
    network.spawn("users")
    network.router.stop()
    assert _get(f"{docs_url}/schema.json")["services"] == {}
    with pytest.raises(RuntimeError, match="not running"):
        network.router.join()


def test_comma_in_service_name_is_refused():
    class Bad(Service):
        service_name = "a,b"

    with pytest.raises(ValueError, match="comma"):
        Bad().start(TCPTransport("127.0.0.1", _free_port()))


def test_remote_errors_name_the_exception():
    details = {"exception": "KeyError", "traceback": "..."}
    error = RemoteExecutionError("EXECUTION_ERROR", "0", details=details)
    assert str(error) == "[EXECUTION_ERROR] KeyError: 0"
    assert error.message == "0"
    assert str(RemoteExecutionError("EXECUTION_ERROR", "x")) == "[EXECUTION_ERROR] x"
