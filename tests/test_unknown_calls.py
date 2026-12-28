"""Clients calling services and methods that do not exist."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from helpers import docs_call, free_port
from korvo import (
    Client,
    RemoteError,
    RemoteMethodNotFoundError,
    Router,
    Service,
    TCPTransport,
    UnixTransport,
)

pytestmark = pytest.mark.usefixtures("clean_runtime")


class Users(Service):
    service_name = "users"
    limit = 10

    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, user_id: int) -> int:
        self.calls.append("get")
        return user_id

    def _secret(self) -> str:
        self.calls.append("_secret")
        return "secret"

    @classmethod
    def create(cls) -> str:
        return "created"

    def on_client_connect(self, name: str) -> None:
        pass


class Orders(Service):
    service_name = "orders"

    def total(self) -> int:
        return 5


@pytest.fixture(params=["tcp", "unix", "router"])
def network(request, clean_runtime, started, tmp_path):
    """``(transport, users)`` with ``users`` and ``orders`` reachable on it."""
    if request.param == "unix":
        transport = UnixTransport(tmp_path / "korvo.sock")
    else:
        transport = TCPTransport("127.0.0.1", free_port())
    users, orders = Users(), Orders()
    if request.param == "router":
        router = Router()
        router.start(transport)
        started.append(router)
    for service in (users, orders):
        if request.param == "router":
            service.connect_to_router(transport)
        else:
            service.start(transport)
        started.append(service)
    return transport, users


@pytest.fixture
def client(network):
    with Client.connect(network[0], timeout=5) as client:
        yield client


def _assert_not_found(call, *names: str) -> None:
    with pytest.raises(RemoteMethodNotFoundError) as caught:
        call()
    assert isinstance(caught.value, RemoteError)
    assert caught.value.code == "METHOD_NOT_FOUND"
    for name in names:
        assert name in str(caught.value)


def test_unknown_service(client):
    _assert_not_found(lambda: client.service("missing").get(1), "missing")
    _assert_not_found(lambda: client.service("missing").get(user_id=1), "missing")


def test_unknown_method(client):
    _assert_not_found(lambda: client.service("users").missing(), "users.missing")
    # Whatever the arguments: the name is looked up before they are checked.
    _assert_not_found(lambda: client.service("users").missing(1, a="x"), "users.missing")


def test_method_of_another_service(client):
    assert client.service("orders").total() == 5
    _assert_not_found(lambda: client.service("users").total(), "users.total")
    _assert_not_found(lambda: client.service("orders").get(1), "orders.get")


@pytest.mark.parametrize("name", ["Users", "USERS", "user", "users ", " users", "users.get", "dispatch"])
def test_service_name_must_match_exactly(client, name):
    _assert_not_found(lambda: client.service(name).get(1))


@pytest.mark.parametrize("name", ["Get", "GET", "ge", "get_"])
def test_method_name_must_match_exactly(client, name):
    _assert_not_found(lambda: getattr(client.service("users"), name)(1), f"users.{name}")


@pytest.mark.parametrize(
    "name",
    ["start", "stop", "join", "connect_to_router", "on_client_connect", "mode", "service_name", "limit", "create"],
)
def test_other_attributes_of_a_service_are_not_methods(network, client, name):
    _assert_not_found(getattr(client.service("users"), name), f"users.{name}")
    # In particular, a client cannot stop a service.
    assert network[1].mode is not None
    assert client.service("users").get(1) == 1


def test_private_methods_cannot_be_called(network, client):
    with pytest.raises(AttributeError):
        client.service("users")._secret()
    # Nor by going around the check in the proxy.
    _assert_not_found(lambda: client._call("users", "_secret", (), {}), "users._secret")
    _assert_not_found(lambda: client._call("users", "__init__", (), {}), "users.__init__")
    assert network[1].calls == []


def test_empty_names(client):
    with pytest.raises(ValueError, match="non-empty"):
        client.service("")
    _assert_not_found(lambda: client._call("users", "", (), {}))


def test_client_works_after_unknown_calls(network, client):
    for n in range(20):
        _assert_not_found(client.service("missing").get)
        _assert_not_found(client.service("users").missing)
        assert client.service("users").get(n) == n
    assert network[1].calls == ["get"] * 20


def test_unknown_and_known_calls_in_parallel(client):
    def call(n: int):
        service, method = [("users", "get"), ("users", "missing"), ("missing", "get")][n % 3]
        try:
            return getattr(client.service(service), method)(n)
        except RemoteMethodNotFoundError:
            return "not found"

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(call, range(60)))
    assert results == [n if n % 3 == 0 else "not found" for n in range(60)]


def test_stopped_service_becomes_unknown_and_comes_back(network, client):
    transport, users = network
    behind_router = users.mode == "worker"
    assert client.service("users").get(1) == 1

    users.stop()
    _assert_not_found(lambda: client.service("users").get(1), "users")
    assert client.service("orders").total() == 5

    if behind_router:
        users.connect_to_router(transport)
    else:
        users.start(transport)
    assert client.service("users").get(2) == 2


def test_router_without_services(started):
    transport = TCPTransport("127.0.0.1", free_port())
    router = Router()
    router.start(transport)
    started.append(router)
    with Client.connect(transport, timeout=5) as client:
        _assert_not_found(lambda: client.service("users").get(1), "'users' is not connected")


def test_docs_report_unknown_calls(network, docs_port):
    for method in ("missing.get", "users.missing", "users.stop", "users._secret", "users", "users.", ".get", ""):
        status, error = docs_call(docs_port, method)
        assert (status, error["code"]) == (404, "METHOD_NOT_FOUND"), method
    assert docs_call(docs_port, "users.get", user_id=1) == (200, 1)
