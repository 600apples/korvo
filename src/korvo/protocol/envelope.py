"""Request and response frames: MessagePack arrays, coded by msgspec.

=========  ==================================
Request    ``[method, args, kwargs]``
Success    ``[0, value]``
Failure    ``[1, code, message, details]``
=========  ==================================

Values keep every type MessagePack has: ``None``, booleans, integers of up to
64 bits, floats, text, bytes, lists, dicts and timezone-aware datetimes. Pydantic
turns the others into those (models become dicts, UUIDs text, …), and the
receiver validates them back into the types its method asks for.
"""

from __future__ import annotations

from typing import Any

import msgspec
from pydantic import TypeAdapter
from pydantic_core import to_jsonable_python

from korvo.protocol.exceptions import ProtocolError, SerializationError


class Request(msgspec.Struct, array_like=True):
    method: str
    args: list[Any]
    kwargs: dict[str, Any]


class Success(msgspec.Struct, array_like=True, tag=0):
    value: Any


class Failure(msgspec.Struct, array_like=True, tag=1):
    code: str
    message: str
    details: Any = None


def _jsonable_or_text(value: Any) -> Any:
    try:
        return to_jsonable_python(value)
    except Exception:  # noqa: BLE001 — error details are shown, not used
        return str(value)


_ANY = TypeAdapter(Any)
# The hooks get what neither the dump in ``_pack`` nor msgspec knows, e.g. paths.
_ENCODER = msgspec.msgpack.Encoder(enc_hook=to_jsonable_python)
_ERROR_DETAILS_ENCODER = msgspec.msgpack.Encoder(enc_hook=_jsonable_or_text)
_REQUEST_DECODER = msgspec.msgpack.Decoder(Request)
_RESPONSE_DECODER = msgspec.msgpack.Decoder(Success | Failure)


def encode_request(
    method: str, args: list[Any] | tuple[Any, ...], kwargs: dict[str, Any]
) -> bytes:
    """Encode a call of ``service.method``.

    Raises:
        SerializationError: If an argument cannot be sent.
    """
    return _pack(_ENCODER, Request, method, args, kwargs)


def decode_request(frame: bytes) -> Request:
    """Decode a request frame.

    Raises:
        ProtocolError: If *frame* is not a request.
    """
    return _unpack(_REQUEST_DECODER, frame)


def encode_success(value: Any) -> bytes:
    """Encode the result of a call.

    Raises:
        SerializationError: If *value* cannot be sent.
    """
    return _pack(_ENCODER, Success, value)


def encode_error(code: str, message: str, *, details: Any = None) -> bytes:
    """Encode an error. Never fails: details that cannot be sent are left out."""
    # A lone surrogate, e.g. from an undecodable file name, is not valid UTF-8.
    message = message.encode("utf-8", "backslashreplace").decode("utf-8")
    try:
        return _pack(_ERROR_DETAILS_ENCODER, Failure, code, message, details)
    except SerializationError:
        return _pack(_ERROR_DETAILS_ENCODER, Failure, code, message, None)


def decode_response(frame: bytes) -> tuple[bool, Any]:
    """Decode a response frame.

    Returns:
        ``(True, value)``, or ``(False, {"code", "message", "details"?})``.

    Raises:
        ProtocolError: If *frame* is not a response.
    """
    response = _unpack(_RESPONSE_DECODER, frame)
    if isinstance(response, Success):
        return True, response.value
    error = {"code": response.code, "message": response.message}
    if response.details is not None:
        error["details"] = response.details
    return False, error


def _pack(encoder: msgspec.msgpack.Encoder, kind: type, *fields: Any) -> bytes:
    # Pydantic goes first: msgspec would encode a Pydantic dataclass by itself,
    # including the fields it is told to exclude.
    try:
        return encoder.encode(kind(*_ANY.dump_python(fields)))
    except Exception:  # noqa: BLE001 — retried below
        pass
    # Some values only have a JSON form, e.g. sets of models. It is not the first
    # choice, as it has no bytes.
    try:
        return encoder.encode(kind(*_ANY.dump_python(fields, mode="json")))
    except Exception as exc:  # noqa: BLE001 — serializers may raise anything
        raise SerializationError(
            f"Cannot encode {kind.__name__.lower()}: {exc}"
        ) from exc


def _unpack(decoder: msgspec.msgpack.Decoder, frame: bytes) -> Any:
    try:
        return decoder.decode(frame)
    # Older msgspec versions raise UnicodeDecodeError themselves.
    except (msgspec.DecodeError, UnicodeDecodeError, RecursionError) as exc:
        raise ProtocolError(f"Invalid frame: {exc}") from exc
