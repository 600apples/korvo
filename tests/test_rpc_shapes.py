"""Argument calling styles, return shapes, and non-serializable negatives."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import pytest
from daffi import _service as daffi_nodes
from pydantic import BaseModel, Field

from helpers import docs_call, free_port
from korvo import (
    Client,
    Docs,
    RemoteExecutionError,
    RemoteSerializationError,
    RemoteValidationError,
    Router,
    SerializationError,
    Service,
    TCPTransport,
)
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING


class Address(BaseModel):
    city: str
    zip: str = "00000"


class Person(BaseModel):
    id: int
    name: str
    address: Address
    tags: list[str] = Field(default_factory=list)


class Shapes(Service):
    """Methods that exercise argument kinds and return shapes."""

    service_name = "shapes"

    # --- argument styles -------------------------------------------------

    def positional_only(self, a: int, b: int, /) -> int:
        return a + b

    def keyword_only(self, *, name: str, times: int = 1) -> str:
        return name * times

    def mixed(self, a: int, b: int = 0, /, *, flag: bool = False) -> dict[str, Any]:
        return {"a": a, "b": b, "flag": flag}

    def defaults(self, left: int, right: int = 10) -> int:
        return left + right

    def model_in(self, person: Person) -> str:
        return f"{person.name}@{person.address.city}"

    def many_kwargs(self, *, x: int, y: str, z: bool) -> dict[str, Any]:
        return {"x": x, "y": y, "z": z}

    def varargs(self, head: int, *rest: int, tag: str = "", **extra: int) -> dict[str, Any]:
        return {"head": head, "rest": list(rest), "tag": tag, "extra": extra}

    # --- return shapes ---------------------------------------------------

    def ret_none(self) -> None:
        return None

    def ret_bool(self) -> bool:
        return True

    def ret_int(self) -> int:
        return 42

    def ret_big_int(self) -> int:
        return 2**64 - 1

    def ret_too_big_int(self) -> int:
        return 2**70

    def ret_unknown(self):
        return [object()]

    def ret_keys(self) -> dict[int, bytes]:
        return {1: b"\xff"}

    def ret_aware(self) -> datetime:
        return datetime(2026, 1, 1, 12, tzinfo=timezone(timedelta(hours=2)))

    def same(self, value: Any) -> Any:
        return value

    def rebuilt(self, when: datetime, key: UUID, raw: bytes, names: set[str]) -> list[str]:
        return [type(v).__name__ for v in (when, key, raw, names)]

    def ret_float(self) -> float:
        return 1.5

    def ret_str(self) -> str:
        return "ok"

    def ret_bytes(self) -> bytes:
        return b"raw\xff"

    def ret_tuple(self) -> tuple[int, str, bool]:
        return (1, "two", True)

    def ret_list(self) -> list[int]:
        return [1, 2, 3]

    def ret_dict(self) -> dict[str, Any]:
        return {"n": 1, "items": [1, 2]}

    def ret_model(self) -> Person:
        return Person(id=1, name="Ada", address=Address(city="London"), tags=["a"])

    def ret_models(self) -> list[Person]:
        return [
            Person(id=1, name="Ada", address=Address(city="London")),
            Person(id=2, name="Linus", address=Address(city="Helsinki", zip="00100")),
        ]

    def ret_nested(self) -> dict[str, Person | None]:
        return {
            "primary": Person(id=3, name="Grace", address=Address(city="NYC")),
            "backup": None,
        }

    def ret_datetime(self) -> datetime:
        return datetime(2026, 3, 4, 5, 6, 7)

    def ret_uuid(self) -> UUID:
        return UUID(int=1)

    def ret_date(self) -> date:
        return date(2026, 12, 28)

    def boom(self) -> Person:
        # Invalid for the annotated return type → validation on the way out.
        return {"id": "bad"}  # type: ignore[return-value]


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
def shapes(started):
    port = free_port()
    service = Shapes()
    service.start(TCPTransport("127.0.0.1", port))
    started.append(service)
    return port


@pytest.fixture
def client(shapes):
    with Client.connect(TCPTransport("127.0.0.1", shapes), timeout=5) as c:
        yield c.service("shapes")


@pytest.fixture
def docs_port(started):
    docs = Docs()
    port = free_port()
    docs.serve(port=port)
    started.append(docs)
    return port


# ── argument calling styles ───────────────────────────────────────────────────


def test_positional_only_args(client):
    assert client.positional_only(2, 3) == 5
    with pytest.raises(RemoteValidationError):
        client.positional_only(a=2, b=3)


def test_keyword_only_args(client):
    assert client.keyword_only(name="ab", times=3) == "ababab"
    assert client.keyword_only(name="x") == "x"
    with pytest.raises(RemoteValidationError):
        client.keyword_only("ab", 3)


def test_mixed_positional_and_keyword_only(client):
    assert client.mixed(1) == {"a": 1, "b": 0, "flag": False}
    assert client.mixed(1, 2) == {"a": 1, "b": 2, "flag": False}
    assert client.mixed(1, 2, flag=True) == {"a": 1, "b": 2, "flag": True}
    assert client.mixed(1, flag=True) == {"a": 1, "b": 0, "flag": True}
    with pytest.raises(RemoteValidationError):
        client.mixed(1, 2, True)  # flag is keyword-only


def test_defaults_positional_and_keyword(client):
    assert client.defaults(5) == 15
    assert client.defaults(5, 7) == 12
    assert client.defaults(5, right=7) == 12
    assert client.defaults(left=5, right=7) == 12


def test_pydantic_model_as_positional_and_keyword(client):
    person = Person(id=9, name="Ada", address=Address(city="London"), tags=["rpc"])
    assert client.model_in(person) == "Ada@London"
    assert client.model_in(person=person) == "Ada@London"
    assert (
        client.model_in({"id": 9, "name": "Ada", "address": {"city": "London"}})
        == "Ada@London"
    )


def test_many_keyword_only(client):
    assert client.many_kwargs(x=1, y="y", z=True) == {"x": 1, "y": "y", "z": True}
    with pytest.raises(RemoteValidationError):
        client.many_kwargs(1, "y", True)


def test_varargs_and_varkw(client):
    assert client.varargs(1, 2, 3, tag="t", n=9) == {
        "head": 1,
        "rest": [2, 3],
        "tag": "t",
        "extra": {"n": 9},
    }
    assert client.varargs(1) == {"head": 1, "rest": [], "tag": "", "extra": {}}


# ── return shapes ─────────────────────────────────────────────────────────────


def test_primitive_returns(client):
    assert client.ret_none() is None
    assert client.ret_bool() is True
    assert client.ret_int() == 42
    assert client.ret_big_int() == 2**64 - 1
    assert client.ret_float() == 1.5
    assert client.ret_str() == "ok"
    assert client.ret_bytes() == b"raw\xff"


def test_collection_returns(client):
    # Tuples travel as JSON arrays.
    assert client.ret_tuple() == [1, "two", True]
    assert client.ret_list() == [1, 2, 3]
    assert client.ret_dict() == {"n": 1, "items": [1, 2]}


def test_pydantic_model_returns(client):
    assert client.ret_model() == {
        "id": 1,
        "name": "Ada",
        "address": {"city": "London", "zip": "00000"},
        "tags": ["a"],
    }
    models = client.ret_models()
    assert models == [
        {"id": 1, "name": "Ada", "address": {"city": "London", "zip": "00000"}, "tags": []},
        {
            "id": 2,
            "name": "Linus",
            "address": {"city": "Helsinki", "zip": "00100"},
            "tags": [],
        },
    ]
    nested = client.ret_nested()
    assert nested["backup"] is None
    assert nested["primary"]["name"] == "Grace"
    assert nested["primary"]["address"]["city"] == "NYC"


def test_jsonable_scalar_returns(client):
    assert client.ret_datetime() == "2026-03-04T05:06:07"
    assert client.ret_uuid() == str(UUID(int=1))
    assert client.ret_date() == "2026-12-28"


def test_results_keep_their_type(client):
    assert client.ret_keys() == {1: b"\xff"}
    aware = client.ret_aware()
    assert aware == datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    assert aware.utcoffset() == timedelta(0)
    value = {"raw": [b"\xff\x00"], 7: {"deep": [None, 1.5, True]}}
    assert client.same(value) == value


def test_arguments_are_rebuilt_as_the_annotated_types(client):
    types = client.rebuilt(datetime(2026, 1, 1), UUID(int=1), b"\xff", {"a"})
    assert types == ["datetime", "UUID", "bytes", "set"]
    aware = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert client.rebuilt(aware, UUID(int=1), b"", set())[0] == "datetime"


def test_invalid_return_is_validation_error(client):
    with pytest.raises(RemoteValidationError):
        client.boom()


# ── Docs Try-it (kwargs only on the wire from the UI) ─────────────────────────


def test_docs_keyword_only_and_model_returns(shapes, docs_port):
    assert docs_call(docs_port, "shapes.keyword_only", name="z", times=2) == (
        200,
        "zz",
    )
    assert docs_call(docs_port, "shapes.defaults", left=1, right=2) == (200, 3)
    assert docs_call(docs_port, "shapes.ret_tuple") == (200, [1, "two", True])
    status, body = docs_call(docs_port, "shapes.ret_model")
    assert status == 200
    assert body["name"] == "Ada"
    assert body["address"]["city"] == "London"

    status, body = docs_call(
        docs_port,
        "shapes.model_in",
        person={"id": 1, "name": "Ada", "address": {"city": "Paris"}},
    )
    assert (status, body) == (200, "Ada@Paris")


def test_docs_rejects_bad_model_payload(shapes, docs_port):
    status, error = docs_call(
        docs_port, "shapes.model_in", person={"id": "x", "name": "Ada"}
    )
    assert status == 422
    assert error["code"] == "VALIDATION_ERROR"


def test_docs_missing_required_keyword(shapes, docs_port):
    status, error = docs_call(docs_port, "shapes.keyword_only")
    assert status == 422
    assert error["code"] == "VALIDATION_ERROR"


def test_docs_show_what_json_has_no_type_for(shapes, docs_port):
    assert docs_call(docs_port, "shapes.ret_keys") == (200, {"1": "\\xff"})
    assert docs_call(docs_port, "shapes.ret_aware") == (200, "2026-01-01T10:00:00+00:00")


def test_docs_report_values_that_cannot_be_sent(shapes, docs_port):
    status, error = docs_call(docs_port, "shapes.same", value=2**70)
    assert (status, error["code"]) == (400, "SERIALIZATION_ERROR")
    status, error = docs_call(docs_port, "shapes.ret_too_big_int")
    assert (status, error["code"]) == (500, "SERIALIZATION_ERROR")


# ── behind a router ───────────────────────────────────────────────────────────


def test_shapes_behind_router(started):
    port = free_port()
    router = Router()
    router.start(TCPTransport("127.0.0.1", port))
    started.append(router)

    service = Shapes()
    service.connect_to_router(TCPTransport("127.0.0.1", port))
    started.append(service)

    with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as c:
        shapes = c.service("shapes")
        assert shapes.positional_only(4, 5) == 9
        assert shapes.keyword_only(name="hi", times=2) == "hihi"
        assert shapes.mixed(7, flag=True) == {"a": 7, "b": 0, "flag": True}
        assert shapes.ret_model()["address"]["city"] == "London"
        assert shapes.ret_tuple() == [1, "two", True]


# ── negative: non-serializable / bad wire values ──────────────────────────────


def test_non_serializable_argument_refused_on_client(client):
    with pytest.raises(SerializationError, match="Cannot encode"):
        client.keyword_only(name=object())  # type: ignore[arg-type]


def test_non_serializable_nested_in_list(client):
    with pytest.raises(SerializationError, match="Cannot encode"):
        client.model_in([object()])  # type: ignore[arg-type]


def test_too_big_integer_argument_is_refused_on_client(client):
    for value in (2**64, -(2**63) - 1, [2**70], {"n": 2**70}):
        with pytest.raises(SerializationError, match="Cannot encode"):
            client.same(value)
    # The connection is still fine.
    assert client.same(2**64 - 1) == 2**64 - 1
    assert client.same(-(2**63)) == -(2**63)


@pytest.mark.parametrize("method", ["ret_too_big_int", "ret_unknown"])
def test_result_that_cannot_be_sent(client, method):
    with pytest.raises(RemoteSerializationError, match="Cannot encode success"):
        getattr(client, method)()
    assert client.ret_int() == 42


def test_wrong_type_for_primitive_param(client):
    with pytest.raises(RemoteValidationError):
        client.positional_only("a", "b")  # type: ignore[arg-type]
    with pytest.raises(RemoteValidationError):
        client.defaults(left="nope")  # type: ignore[arg-type]


def test_wrong_type_for_model_field(client):
    with pytest.raises(RemoteValidationError):
        client.model_in({"id": "nope", "name": "Ada", "address": {"city": "X"}})


def test_missing_required_model_field(client):
    with pytest.raises(RemoteValidationError):
        client.model_in({"id": 1, "name": "Ada"})  # address missing


def test_extra_unexpected_keyword(client):
    with pytest.raises(RemoteValidationError):
        client.defaults(1, unexpected=True)


def test_too_many_positionals(client):
    with pytest.raises(RemoteValidationError):
        client.defaults(1, 2, 3)


def test_bytes_return_and_str_rejects_mapping(client):
    assert client.ret_bytes() == b"raw\xff"
    # Pydantic may coerce bytes→str; a mapping must not become a string.
    with pytest.raises(RemoteValidationError):
        client.keyword_only(name={"not": "a string"})  # type: ignore[arg-type]


def test_execution_error_still_named(client):
    # Control: a raised exception is not confused with validation/serialization.
    class Fail(Service):
        service_name = "fail"

        def go(self) -> int:
            raise RuntimeError("nope")

    port = free_port()
    service = Fail()
    service.start(TCPTransport("127.0.0.1", port))
    try:
        with Client.connect(TCPTransport("127.0.0.1", port), timeout=5) as c:
            with pytest.raises(RemoteExecutionError, match="nope"):
                c.service("fail").go()
    finally:
        service.stop()
