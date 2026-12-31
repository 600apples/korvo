"""Docs proxy and RPC across several routers in one process."""

from __future__ import annotations

import subprocess
import sys

import pytest
from daffi import _service as daffi_nodes

from helpers import docs_call, docs_schema, free_port, free_ports
from korvo import Client, Docs, RemoteMethodNotFoundError, Router, Service, TCPTransport, UnixTransport
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING

# Worker process: connect the named services to a router port from argv.
WORKER = """
import sys
from korvo import Service, TCPTransport

port = int(sys.argv[1])
tag = sys.argv[2]
services = []
for name in sys.argv[3:]:
    cls = type(
        name.title(),
        (Service,),
        {
            "service_name": name,
            "who": lambda self: self.service_name,
            "mark": lambda self, _tag=tag: _tag,
        },
    )
    service = cls()
    service.connect_to_router(TCPTransport("127.0.0.1", port))
    services.append(service)
print("ready", flush=True)
sys.stdin.readline()
for service in services:
    service.stop()
"""


class Local(Service):
    service_name = "local"

    def who(self) -> str:
        return "local-in-process"


class Shop(Service):
    service_name = "shop"

    def __init__(self, label: str) -> None:
        self._label = label

    def who(self) -> str:
        return self._label


@pytest.fixture(autouse=True)
def clean():
    REGISTRY.clear()
    RUNNING.clear()
    yield
    REGISTRY.clear()
    RUNNING.clear()
    assert daffi_nodes._nodes == []
    assert RUNNING.routers() == []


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


def _spawn(workers, port: int, tag: str, *services: str) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, "-c", WORKER, str(port), tag, *services],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    workers.append(proc)
    assert proc.stdout.readline() == "ready\n"
    return proc


def test_docs_show_services_from_every_router(started, docs_port, workers):
    left, right = free_ports(2)
    first, second = Router(), Router()
    first.start(TCPTransport("127.0.0.1", left))
    second.start(TCPTransport("127.0.0.1", right))
    started.extend([first, second])

    assert docs_schema(docs_port)["services"] == {}

    _spawn(workers, left, "L", "users")
    _spawn(workers, right, "R", "orders", "stock")

    services = docs_schema(docs_port)["services"]
    assert sorted(services) == ["orders", "stock", "users"]
    assert services["users"]["endpoint"]["port"] == left
    assert services["orders"]["endpoint"]["port"] == right
    assert services["stock"]["endpoint"]["mode"] == "worker"


def test_docs_try_it_routes_to_the_right_router(started, docs_port, workers):
    left, right = free_ports(2)
    first, second = Router(), Router()
    first.start(TCPTransport("127.0.0.1", left))
    second.start(TCPTransport("127.0.0.1", right))
    started.extend([first, second])

    _spawn(workers, left, "left-router", "users")
    _spawn(workers, right, "right-router", "orders")

    assert docs_call(docs_port, "users.mark") == (200, "left-router")
    assert docs_call(docs_port, "orders.mark") == (200, "right-router")
    assert docs_call(docs_port, "users.who") == (200, "users")
    assert docs_call(docs_port, "missing.who")[0] == 404


def test_docs_merge_same_service_name_keeps_first_router(started, docs_port, workers):
    left, right = free_ports(2)
    first, second = Router(), Router()
    first.start(TCPTransport("127.0.0.1", left))
    second.start(TCPTransport("127.0.0.1", right))
    started.extend([first, second])

    _spawn(workers, left, "first", "echo")
    _spawn(workers, right, "second", "echo")

    services = docs_schema(docs_port)["services"]
    assert list(services) == ["echo"]
    assert services["echo"]["endpoint"]["port"] == left

    # Try-it walks routers in registration order; the first that hosts it wins.
    assert docs_call(docs_port, "echo.mark") == (200, "first")


def test_local_service_wins_over_router_peer_with_same_name(
    started, docs_port, workers
):
    port = free_port()
    router = Router()
    router.start(TCPTransport("127.0.0.1", port))
    started.append(router)
    _spawn(workers, port, "remote", "shop")

    local = Shop("local-shop")
    local.start(TCPTransport("127.0.0.1", free_port()))
    started.append(local)

    services = docs_schema(docs_port)["services"]
    assert services["shop"]["endpoint"]["mode"] == "service"
    assert docs_call(docs_port, "shop.who") == (200, "local-shop")


def test_docs_mix_local_and_two_routers(started, docs_port, workers, tmp_path):
    tcp_port, = free_ports(1)
    unix_path = tmp_path / "router.sock"
    tcp_router, unix_router = Router(), Router()
    tcp_router.start(TCPTransport("127.0.0.1", tcp_port))
    unix_router.start(UnixTransport(unix_path))
    started.extend([tcp_router, unix_router])

    local = Local()
    local.start(TCPTransport("127.0.0.1", free_port()))
    started.append(local)

    _spawn(workers, tcp_port, "tcp", "users")

    remote = Shop("unix-shop")
    remote.connect_to_router(UnixTransport(unix_path))
    started.append(remote)

    services = docs_schema(docs_port)["services"]
    assert sorted(services) == ["local", "shop", "users"]
    assert docs_call(docs_port, "local.who") == (200, "local-in-process")
    assert docs_call(docs_port, "users.mark") == (200, "tcp")
    assert docs_call(docs_port, "shop.who") == (200, "unix-shop")


def test_stopping_one_router_drops_only_its_services(started, docs_port, workers):
    left, right = free_ports(2)
    first, second = Router(), Router()
    first.start(TCPTransport("127.0.0.1", left))
    second.start(TCPTransport("127.0.0.1", right))
    started.extend([first, second])

    _spawn(workers, left, "L", "users")
    _spawn(workers, right, "R", "orders")

    first.stop()
    started.remove(first)

    services = docs_schema(docs_port)["services"]
    assert list(services) == ["orders"]
    assert docs_call(docs_port, "orders.mark") == (200, "R")
    status, error = docs_call(docs_port, "users.who")
    assert status == 404 and "not started" in error["message"]


def test_client_on_one_router_cannot_see_the_other(started, workers):
    left, right = free_ports(2)
    first, second = Router(), Router()
    first.start(TCPTransport("127.0.0.1", left))
    second.start(TCPTransport("127.0.0.1", right))
    started.extend([first, second])

    _spawn(workers, left, "L", "users")
    _spawn(workers, right, "R", "orders")

    with Client.connect(TCPTransport("127.0.0.1", left), timeout=5) as client:
        assert client.service("users").who() == "users"
        with pytest.raises(RemoteMethodNotFoundError):
            client.service("orders").who()

    with Client.connect(TCPTransport("127.0.0.1", right), timeout=5) as client:
        assert client.service("orders").who() == "orders"
        with pytest.raises(RemoteMethodNotFoundError):
            client.service("users").who()


def test_in_process_workers_on_separate_routers(started, docs_port):
    left, right = free_ports(2)
    first, second = Router(), Router()
    first.start(TCPTransport("127.0.0.1", left))
    second.start(TCPTransport("127.0.0.1", right))
    started.extend([first, second])

    class Users(Service):
        service_name = "users"

        def who(self) -> str:
            return "users-side"

    class Orders(Service):
        service_name = "orders"

        def who(self) -> str:
            return "orders-side"

    users, orders = Users(), Orders()
    users.connect_to_router(TCPTransport("127.0.0.1", left))
    orders.connect_to_router(TCPTransport("127.0.0.1", right))
    started.extend([users, orders])

    assert sorted(docs_schema(docs_port)["services"]) == ["orders", "users"]
    assert docs_call(docs_port, "users.who") == (200, "users-side")
    assert docs_call(docs_port, "orders.who") == (200, "orders-side")

    with Client.connect(TCPTransport("127.0.0.1", left), timeout=5) as client:
        assert client.service("users").who() == "users-side"


def test_router_start_twice_is_refused(started):
    router = Router()
    router.start(TCPTransport("127.0.0.1", free_port()))
    started.append(router)
    with pytest.raises(RuntimeError, match="already running"):
        router.start(TCPTransport("127.0.0.1", free_port()))


def test_docs_follow_service_joining_second_router_later(started, docs_port, workers):
    left, right = free_ports(2)
    first, second = Router(), Router()
    first.start(TCPTransport("127.0.0.1", left))
    second.start(TCPTransport("127.0.0.1", right))
    started.extend([first, second])

    _spawn(workers, left, "early", "users")
    assert list(docs_schema(docs_port)["services"]) == ["users"]

    _spawn(workers, right, "late", "orders")
    assert sorted(docs_schema(docs_port)["services"]) == ["orders", "users"]
    assert docs_call(docs_port, "orders.mark") == (200, "late")
