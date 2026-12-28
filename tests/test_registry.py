import pytest
from pydantic import BaseModel, ValidationError

from korvo.documentation.schema import build_rpc_schema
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

    async def get_user(self, user_id: int) -> User:
        return User(id=user_id, name="Ada")

    async def create_user(self, data: CreateUser) -> User:
        return User(id=1, name=data.name)

    def _private(self) -> None:
        return None

    async def on_client_connect(self, name: str) -> None:
        return None

    async def on_client_disconnect(self, name: str) -> None:
        return None


class DefaultNameService(Service):
    async def ping(self) -> str:
        return "pong"


@pytest.fixture(autouse=True)
def clean_global_registry():
    REGISTRY.clear()
    yield
    REGISTRY.clear()


@pytest.fixture
def registry():
    reg = ServiceRegistry()
    yield reg
    reg.clear()


def test_registers_public_methods(registry: ServiceRegistry):
    svc = UserService()
    registry.register_service(svc)
    names = {m.qualified_name for m in registry.list_methods()}
    assert names == {"users.get_user", "users.create_user"}
    assert "users.start" not in names
    assert "users._private" not in names
    assert "users.on_client_connect" not in names
    assert "users.on_client_disconnect" not in names


def test_member_hooks_not_in_schema():
    REGISTRY.register_service(UserService())
    schema = build_rpc_schema()
    methods = schema["services"]["users"]["methods"]
    assert "get_user" in methods
    assert "on_client_connect" not in methods
    assert "on_client_disconnect" not in methods


def test_default_service_name_is_class_name():
    svc = DefaultNameService()
    assert svc.service_name == "DefaultNameService"
    REGISTRY.register_service(svc)
    assert REGISTRY.get_method("DefaultNameService.ping") is not None


def test_bind_and_validate_model(registry: ServiceRegistry):
    svc = UserService()
    registry.register_service(svc)
    method = registry.get_method("users.create_user")
    assert method is not None
    bound = method.bind_and_validate(
        [],
        {"data": {"name": "Ada", "email": "ada@example.com"}},
    )
    assert isinstance(bound["data"], CreateUser)
    assert bound["data"].name == "Ada"


def test_bind_and_validate_rejects_bad_types(registry: ServiceRegistry):
    svc = UserService()
    registry.register_service(svc)
    method = registry.get_method("users.get_user")
    assert method is not None
    with pytest.raises(ValidationError):
        method.bind_and_validate(["not-an-int"], {})


def test_call_arguments_respects_parameter_kinds(registry: ServiceRegistry):
    import inspect

    class Kinds(Service):
        service_name = "kinds"

        def mixed(self, a: int, b: int = 0, /, *, flag: bool = False) -> int:
            return a + b + int(flag)

    registry.register_service(Kinds())
    method = registry.get_method("kinds.mixed")
    assert method is not None
    assert [p.kind for p in method.parameters] == [
        inspect.Parameter.POSITIONAL_ONLY,
        inspect.Parameter.POSITIONAL_ONLY,
        inspect.Parameter.KEYWORD_ONLY,
    ]
    validated = method.bind_and_validate([1, 2], {"flag": True})
    args, kwargs = method.call_arguments(validated)
    assert args == (1, 2)
    assert kwargs == {"flag": True}

    # Positional-or-keyword values stay in *args so they do not clash with *varargs.
    class Stars(Service):
        service_name = "stars"

        def pack(self, head: int, *rest: int, tag: str = "") -> tuple:
            return head, rest, tag

    registry.register_service(Stars())
    pack = registry.get_method("stars.pack")
    assert pack is not None
    validated = pack.bind_and_validate([1, 2, 3], {"tag": "t"})
    assert pack.call_arguments(validated) == ((1, 2, 3), {"tag": "t"})
