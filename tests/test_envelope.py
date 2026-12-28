"""Request and response frames, and the values they carry."""

from __future__ import annotations

import dataclasses
import enum
import math
from collections import OrderedDict, deque
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, NamedTuple
from uuid import UUID

import msgspec
import pytest
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    RootModel,
    SecretStr,
    computed_field,
    field_serializer,
)
from pydantic.dataclasses import dataclass as pydantic_dataclass

from korvo import SerializationError, Service
from korvo.dispatcher import Dispatcher
from korvo.protocol.envelope import (
    decode_request,
    decode_response,
    encode_error,
    encode_request,
    encode_success,
)
from korvo.protocol.exceptions import ErrorCode, ProtocolError
from korvo.registry.registry import ServiceRegistry


def _sent(value: Any) -> Any:
    """*value* as it arrives, both as a result and as an argument."""
    ok, result = decode_response(encode_success(value))
    assert ok is True
    request = decode_request(encode_request("s.m", [value], {"key": value}))
    assert repr(request.args[0]) == repr(request.kwargs["key"]) == repr(result)
    return result


# ── frames ────────────────────────────────────────────────────────────────────


def test_request_roundtrip():
    request = decode_request(encode_request("users.get", (1, "a"), {"x": True}))
    assert (request.method, request.args, request.kwargs) == (
        "users.get",
        [1, "a"],
        {"x": True},
    )


def test_frames_are_plain_messagepack():
    # What a client in another language has to send and understand.
    decode = msgspec.msgpack.decode
    assert decode(encode_request("s.m", (1,), {"a": 2})) == ["s.m", [1], {"a": 2}]
    assert decode(encode_success("hi")) == [0, "hi"]
    assert decode(encode_error("CODE", "bad")) == [1, "CODE", "bad", None]


def test_error_roundtrip():
    details = [{"loc": ["user_id"]}]
    assert decode_response(encode_error("CODE", "bad", details=details)) == (
        False,
        {"code": "CODE", "message": "bad", "details": details},
    )
    assert decode_response(encode_error("CODE", "bad")) == (
        False,
        {"code": "CODE", "message": "bad"},
    )


def test_method_name_and_message_may_be_long():
    # Both were limited to 65535 bytes once.
    name = "s." + "m" * 70_000
    assert decode_request(encode_request(name, (), {})).method == name
    ok, error = decode_response(encode_error("CODE", "x" * 70_000))
    assert not ok and len(error["message"]) == 70_000


_REQUEST = encode_request("s.m", [1], {"a": 2})
_NOT_FRAMES = {
    "empty": b"",
    "truncated": _REQUEST[:-1],
    "trailing": _REQUEST + b"\x01",
    "garbage": b"\xff\x00\x13",
    "bad utf-8": b"\x93\xa1\xff\x90\x80",
    "huge length": b"\xdd\xff\xff\xff\xff",
}


@pytest.mark.parametrize("decode", [decode_request, decode_response])
@pytest.mark.parametrize("frame", _NOT_FRAMES.values(), ids=_NOT_FRAMES)
def test_malformed_frames(decode, frame):
    with pytest.raises(ProtocolError, match="Invalid frame"):
        decode(frame)


def test_too_deeply_nested_frames():
    nested = b"\x91" * 200_000 + b"\xc0"
    with pytest.raises(ProtocolError, match="Invalid frame"):
        decode_request(b"\x93\xa3s.m" + nested + b"\x80")
    with pytest.raises(ProtocolError, match="Invalid frame"):
        decode_response(b"\x92\x00" + nested)


@pytest.mark.parametrize(
    "message",
    [
        {"method": "s.m"},
        ["s.m"],
        ["s.m", []],
        [1, [], {}],
        [None, [], {}],
        ["s.m", {}, {}],
        ["s.m", [], []],
        ["s.m", [], {1: 2}],
    ],
)
def test_wrong_request_shape(message):
    with pytest.raises(ProtocolError, match="Invalid frame"):
        decode_request(msgspec.msgpack.encode(message))


@pytest.mark.parametrize(
    "message", [[], [0], [1], [1, "CODE"], [2, "x"], ["0", "x"], [1, 5, "x"], {"0": 1}]
)
def test_wrong_response_shape(message):
    with pytest.raises(ProtocolError, match="Invalid frame"):
        decode_response(msgspec.msgpack.encode(message))


# ── values that arrive unchanged ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        False,
        0,
        -1,
        127,
        128,
        2**31,
        -(2**63),
        2**63,
        2**64 - 1,
        0.0,
        -1.5,
        1e308,
        math.inf,
        "",
        "héllo 🎉",
        "a\x00b",
        b"",
        b"\x00\xff",
        [],
        {},
        [1, "a", None, [b"\xff", {"k": [True]}]],
        {"a": {"b": {"c": [1.5]}}},
        {1: "int", None: "none", 1.5: "float", b"b": "bytes", (1, "a"): "tuple"},
        datetime(2026, 1, 2, 3, 4, 5, 678901, tzinfo=timezone.utc),
    ],
    ids=repr,
)
def test_unchanged(value):
    result = _sent(value)
    assert result == value
    assert type(result) is type(value)
    assert _sent([value]) == [value]
    assert _sent({"nested": {"in": value}}) == {"nested": {"in": value}}


def test_nan():
    assert math.isnan(_sent(math.nan))


def test_large_values():
    assert _sent(b"\xff" * 5_000_000) == b"\xff" * 5_000_000
    numbers = [i * 0.1 for i in range(100_000)]
    assert _sent(numbers) == numbers


# ── values that arrive as plain data ──────────────────────────────────────────


class Color(enum.Enum):
    RED = "red"


class Level(enum.IntEnum):
    HIGH = 3


class Point(NamedTuple):
    x: int
    y: int


@dataclasses.dataclass
class Box:
    size: int
    corner: Point


class IntSubclass(int):
    pass


class StrSubclass(str):
    pass


@pytest.mark.parametrize(
    ("value", "arrives"),
    [
        ((1, (2,)), [1, [2]]),
        ({1}, [1]),
        (frozenset({"a"}), ["a"]),
        (deque([1, 2]), [1, 2]),
        (OrderedDict(b=1, a=2), {"b": 1, "a": 2}),
        (bytearray(b"\xff"), b"\xff"),
        (memoryview(b"\xff"), b"\xff"),
        (datetime(2026, 1, 2), "2026-01-02T00:00:00"),
        (date(2026, 1, 2), "2026-01-02"),
        (time(1, 2), "01:02:00"),
        (timedelta(seconds=90), "PT90S"),
        (UUID(int=1), str(UUID(int=1))),
        (Decimal("1.50"), "1.50"),
        (Path("/tmp/x"), "/tmp/x"),
        (Color.RED, "red"),
        (Level.HIGH, 3),
        (Point(1, 2), [1, 2]),
        (Box(1, Point(2, 3)), {"size": 1, "corner": [2, 3]}),
        (IntSubclass(3), 3),
        (StrSubclass("s"), "s"),
        ({UUID(int=1): 1, Color.RED: 2}, {str(UUID(int=1)): 1, "red": 2}),
    ],
    ids=lambda value: repr(value)[:40],
)
def test_as_plain_data(value, arrives):
    assert _sent(value) == arrives
    assert _sent({"nested": [value]}) == {"nested": [arrives]}


def test_generator_is_read_once():
    assert decode_response(encode_success(i * i for i in range(3))) == (True, [0, 1, 4])


def test_aware_datetime_is_the_same_moment_in_utc():
    result = _sent(datetime(2026, 1, 1, 12, tzinfo=timezone(timedelta(hours=2))))
    assert result == datetime(2026, 1, 1, 10, tzinfo=timezone.utc)
    assert result.utcoffset() == timedelta(0)


# ── Pydantic ──────────────────────────────────────────────────────────────────


class Tag(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str


class Account(BaseModel):
    name: str
    password: str = Field(exclude=True)
    token: SecretStr = SecretStr("secret-token")
    avatar: bytes = b"\xff\xd8"
    tags: list[Tag] = []
    joined: datetime | None = None
    cents: int = 0

    @computed_field
    @property
    def label(self) -> str:
        return self.name.upper()

    @field_serializer("cents")
    def _as_text(self, cents: int) -> str:
        return f"{cents / 100:.2f}"


@pydantic_dataclass
class Login:
    user: str
    password: str = Field(exclude=True)


def test_model():
    account = Account(name="ada", password="pw", tags=[Tag(name="x")], cents=150)
    arrives = {
        "name": "ada",
        "token": "**********",
        "avatar": b"\xff\xd8",
        "tags": [{"name": "x"}],
        "joined": None,
        "cents": "1.50",
        "label": "ADA",
    }
    assert _sent(account) == arrives
    assert _sent({"all": [account, (account,)]}) == {"all": [arrives, [arrives]]}


@pytest.mark.parametrize(
    "wrap", [lambda v: v, lambda v: [v], lambda v: {"k": (v,)}], ids=["bare", "list", "dict"]
)
@pytest.mark.parametrize(
    "secret", [Login("ada", "hunter2"), Account(name="ada", password="hunter2")], ids=["dataclass", "model"]
)
def test_excluded_fields_never_leave_the_process(secret, wrap):
    # msgspec alone would encode every field of a Pydantic dataclass.
    for frame in (
        encode_success(wrap(secret)),
        encode_request("s.m", [wrap(secret)], {"k": wrap(secret)}),
        encode_error("CODE", "bad", details=wrap(secret)),
    ):
        assert b"ada" in frame
        assert b"hunter2" not in frame
        assert b"secret-token" not in frame


def test_root_model():
    assert _sent(RootModel[list[int]]([1, 2])) == [1, 2]


def test_values_with_only_a_json_form():
    class Tagged(BaseModel):
        tags: set[Tag]

    class Custom(BaseModel):
        value: Annotated[Any, PlainSerializer(lambda _: "custom", when_used="json")]

    # A set cannot hold the dicts its models become.
    assert _sent({Tag(name="x")}) == [{"name": "x"}]
    assert _sent(Tagged(tags={Tag(name="x")})) == {"tags": [{"name": "x"}]}
    assert _sent(Custom(value=object())) == {"value": "custom"}


# ── values that cannot be sent ────────────────────────────────────────────────


class Broken(BaseModel):
    @computed_field
    @property
    def value(self) -> int:
        raise KeyError("in a serializer")


def _cycle() -> list:
    cycle: list = []
    cycle.append(cycle)
    return cycle


_UNSENDABLE = {
    "2**64": 2**64,
    "-2**63-1": -(2**63) - 1,
    "2**70": 2**70,
    "object": object(),
    "class": int,
    "function": len,
    "exception": ValueError("x"),
    "lone surrogate": "\ud800",
    "cycle": _cycle(),
    "broken serializer": Broken(),
}


@pytest.mark.parametrize("value", _UNSENDABLE.values(), ids=_UNSENDABLE)
def test_unsendable(value):
    for wrapped in (value, [value], {"k": {"k": value}}):
        with pytest.raises(SerializationError, match="Cannot encode success: "):
            encode_success(wrapped)
        with pytest.raises(SerializationError, match="Cannot encode request: "):
            encode_request("s.m", [wrapped], {})
        with pytest.raises(SerializationError, match="Cannot encode request: "):
            encode_request("s.m", [], {"k": wrapped})


def test_too_big_integer_in_a_model():
    class Counter(BaseModel):
        n: int

    assert _sent(Counter(n=2**64 - 1)) == {"n": 2**64 - 1}
    with pytest.raises(SerializationError, match="ints"):
        encode_success(Counter(n=2**64))


# ── errors are always reported ────────────────────────────────────────────────


@pytest.mark.parametrize("value", _UNSENDABLE.values(), ids=_UNSENDABLE)
def test_error_details_never_break_the_error(value):
    ok, error = decode_response(encode_error("CODE", "bad", details={"input": value}))
    assert (ok, error["code"], error["message"]) == (False, "CODE", "bad")


def test_unknown_objects_in_error_details_become_text():
    # Pydantic puts the exception of a failed validator there.
    details = [{"ctx": {"error": ValueError("too short")}, "input": b"\xff"}]
    _, error = decode_response(encode_error("CODE", "bad", details=details))
    assert error["details"] == [{"ctx": {"error": "too short"}, "input": b"\xff"}]


def test_error_message_that_is_not_valid_unicode():
    _, error = decode_response(encode_error("CODE", "file \udcff"))
    assert error["message"] == "file \\udcff"


# ── through the dispatcher ────────────────────────────────────────────────────


@pytest.fixture
def dispatch():
    class Demo(Service):
        service_name = "demo"

        def big(self) -> int:
            return 2**64

        def unknown(self):
            return object()

        def fail(self, message: str) -> None:
            raise RuntimeError(message * 70_000)

        def fail_badly(self) -> None:
            raise RuntimeError("file \udcff")

    registry = ServiceRegistry()
    registry.register_service(Demo())
    return Dispatcher(registry).dispatch


@pytest.mark.parametrize("method", ["demo.big", "demo.unknown"])
def test_dispatch_result_that_cannot_be_sent(dispatch, method):
    ok, error = decode_response(dispatch(encode_request(method, (), {})))
    assert (ok, error["code"]) == (False, ErrorCode.SERIALIZATION_ERROR)
    assert "Cannot encode success" in error["message"]


def test_dispatch_keeps_long_and_odd_exception_messages(dispatch):
    _, error = decode_response(dispatch(encode_request("demo.fail", ("x",), {})))
    assert error["code"] == ErrorCode.EXECUTION_ERROR
    assert error["message"] == "x" * 70_000
    assert error["details"]["exception"] == "RuntimeError"

    _, error = decode_response(dispatch(encode_request("demo.fail_badly", (), {})))
    assert error["code"] == ErrorCode.EXECUTION_ERROR
    assert error["message"] == "file \\udcff"


@pytest.mark.parametrize("frame", _NOT_FRAMES.values(), ids=_NOT_FRAMES)
def test_dispatch_answers_malformed_frames(dispatch, frame):
    ok, error = decode_response(dispatch(frame))
    assert (ok, error["code"]) == (False, ErrorCode.INTERNAL_ERROR)
    assert "Invalid frame" in error["message"]


@pytest.mark.parametrize("method", ["", "demo", "demo.", ".big", "demo.missing"])
def test_dispatch_unknown_names(dispatch, method):
    ok, error = decode_response(dispatch(encode_request(method, (), {})))
    assert (ok, error["code"]) == (False, ErrorCode.METHOD_NOT_FOUND)


def test_dispatch_takes_any_buffer(dispatch):
    # Daffi may hand over a view of its receive buffer.
    frame = memoryview(encode_request("demo.missing", (), {}))
    assert decode_response(memoryview(dispatch(frame)))[0] is False
