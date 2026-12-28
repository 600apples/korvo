"""Process-wide Korvo dispatcher: decode → validate → invoke → encode."""

from __future__ import annotations

import traceback
from typing import Any

from pydantic import ValidationError

from korvo._async_bridge import invoke_maybe_async
from korvo.protocol.envelope import (
    decode_request,
    encode_error,
    encode_success,
)
from korvo.protocol.exceptions import (
    ErrorCode,
    MethodNotFoundError,
    ProtocolError,
    SerializationError,
)
from korvo.registry.registry import REGISTRY, ServiceRegistry
from korvo.runtime import RUNNING


# ``<service>.__schema__`` describes a service, for the Docs of a router. It
# cannot clash with a method, since names starting with "_" are never exposed.
SCHEMA_METHOD = "__schema__"


class Dispatcher:
    """Dispatch a Korvo request frame to a registered service method."""

    def __init__(self, registry: ServiceRegistry | None = None) -> None:
        self.registry = registry or REGISTRY

    def dispatch(self, frame: bytes) -> bytes:
        """Handle one opaque request frame and return an opaque response.

        Sync entry point for Daffi's sync callback runtime. Async service
        methods are executed via the process async bridge.
        """
        try:
            return self._dispatch(frame)
        except ProtocolError as exc:
            return encode_error(ErrorCode.INTERNAL_ERROR, str(exc))
        except SerializationError as exc:
            return encode_error(ErrorCode.SERIALIZATION_ERROR, str(exc))
        except Exception as exc:  # noqa: BLE001 — never leak uncaught errors on the wire
            return encode_error(
                ErrorCode.INTERNAL_ERROR,
                str(exc) or exc.__class__.__name__,
                details={"traceback": traceback.format_exc()},
            )

    def _dispatch(self, frame: bytes) -> bytes:
        request = decode_request(frame)
        method = self.registry.get_method(request.method)
        if method is None:
            service_name, _, name = request.method.rpartition(".")
            if name == SCHEMA_METHOD and self.registry.get_service(service_name):
                return encode_success(self._service_schema(service_name))
            return encode_error(
                ErrorCode.METHOD_NOT_FOUND,
                f"Unknown method: {request.method}",
            )

        try:
            bound_kwargs = method.bind_and_validate(request.args, request.kwargs)
        except TypeError as exc:
            return encode_error(
                ErrorCode.VALIDATION_ERROR,
                str(exc),
                details={"args": request.args, "kwargs": request.kwargs},
            )
        except ValidationError as exc:
            return encode_error(
                ErrorCode.VALIDATION_ERROR,
                "Invalid request",
                details=exc.errors(),
            )

        try:
            call_args, call_kwargs = method.call_arguments(bound_kwargs)
            result = invoke_maybe_async(method.callable, *call_args, **call_kwargs)
        except Exception as exc:  # noqa: BLE001 — map to EXECUTION_ERROR
            return encode_error(
                ErrorCode.EXECUTION_ERROR,
                str(exc) or exc.__class__.__name__,
                details={
                    "exception": exc.__class__.__name__,
                    "traceback": traceback.format_exc(),
                },
            )

        try:
            validated = method.validate_return(result)
        except ValidationError as exc:
            return encode_error(
                ErrorCode.VALIDATION_ERROR,
                "Invalid response",
                details=exc.errors(),
            )

        return encode_success(validated)

    def _service_schema(self, service_name: str) -> dict[str, Any]:
        # Imported late: the Docs import the transports, which import this.
        from korvo.documentation.schema import build_rpc_schema

        schema = build_rpc_schema(self.registry, running=RUNNING)
        return schema["services"][service_name]


# Shared dispatcher used by the Daffi transport callback.
DISPATCHER = Dispatcher()


def dispatch(frame: bytes) -> bytes:
    """Module-level entry point registered as the Daffi ``dispatch`` callback."""
    return DISPATCHER.dispatch(frame)


def lookup_method(qualified_name: str) -> Any:
    """Helper used by tests."""
    method = REGISTRY.get_method(qualified_name)
    if method is None:
        raise MethodNotFoundError(qualified_name)
    return method
