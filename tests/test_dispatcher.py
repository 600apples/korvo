from pydantic import BaseModel

from korvo.dispatcher import Dispatcher
from korvo.protocol.envelope import decode_response, encode_request
from korvo.protocol.exceptions import ErrorCode
from korvo.registry.registry import REGISTRY, ServiceRegistry
from korvo.service import Service


class User(BaseModel):
    id: int
    name: str


class CreateUser(BaseModel):
    name: str
    email: str


class UserService(Service):
    service_name = "users"

    def __init__(self) -> None:
        self._users: dict[int, User] = {}
        self._next_id = 1

    async def get_user(self, user_id: int) -> User:
        return self._users[user_id]

    async def create_user(self, data: CreateUser) -> User:
        user = User(id=self._next_id, name=data.name)
        self._users[user.id] = user
        self._next_id += 1
        return user

    async def boom(self) -> None:
        raise RuntimeError("explode")


def setup_function() -> None:
    REGISTRY.clear()


def teardown_function() -> None:
    REGISTRY.clear()


def test_dispatch_success():
    REGISTRY.register_service(UserService())
    dispatcher = Dispatcher(REGISTRY)
    data = {"name": "Ada", "email": "ada@example.com"}
    frame = encode_request("users.create_user", [], {"data": data})
    response = dispatcher.dispatch(frame)
    ok, data = decode_response(response)
    assert ok is True
    assert data == {"id": 1, "name": "Ada"}


def test_dispatch_method_not_found():
    REGISTRY.register_service(UserService())
    dispatcher = Dispatcher(REGISTRY)
    frame = encode_request("users.missing", [], {})
    response = dispatcher.dispatch(frame)
    ok, error = decode_response(response)
    assert ok is False
    assert error["code"] == ErrorCode.METHOD_NOT_FOUND


def test_dispatch_validation_error():
    REGISTRY.register_service(UserService())
    dispatcher = Dispatcher(REGISTRY)
    frame = encode_request("users.get_user", ["x"], {})
    response = dispatcher.dispatch(frame)
    ok, error = decode_response(response)
    assert ok is False
    assert error["code"] == ErrorCode.VALIDATION_ERROR


def test_dispatch_execution_error():
    REGISTRY.register_service(UserService())
    dispatcher = Dispatcher(REGISTRY)
    frame = encode_request("users.boom", [], {})
    response = dispatcher.dispatch(frame)
    ok, error = decode_response(response)
    assert ok is False
    assert error["code"] == ErrorCode.EXECUTION_ERROR
    assert "explode" in error["message"]


def test_isolated_registry_dispatcher():
    local = ServiceRegistry()
    dispatcher = Dispatcher(local)

    class LocalService(Service):
        service_name = "local"

        async def ping(self) -> str:
            return "pong"

    svc = LocalService()
    local.register_service(svc)
    frame = encode_request("local.ping", [], {})
    response = dispatcher.dispatch(frame)
    ok, data = decode_response(response)
    assert ok is True
    assert data == "pong"


def test_sync_and_async_methods():
    class MixedService(Service):
        service_name = "mixed"

        def add(self, a: int, b: int) -> int:
            return a + b

        async def greet(self, name: str) -> str:
            return f"hi {name}"

    REGISTRY.register_service(MixedService())
    dispatcher = Dispatcher(REGISTRY)

    frame = encode_request("mixed.add", [2, 3], {})
    ok, data = decode_response(dispatcher.dispatch(frame))
    assert ok is True
    assert data == 5

    frame = encode_request("mixed.greet", ["Ada"], {})
    ok, data = decode_response(dispatcher.dispatch(frame))
    assert ok is True
    assert data == "hi Ada"
