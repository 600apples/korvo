"""Korvo protocol and remote error types."""

from __future__ import annotations

from typing import Any


class KorvoError(Exception):
    """Base class for Korvo errors."""


class ProtocolError(KorvoError):
    """Malformed wire envelope or unsupported protocol version."""


class MethodNotFoundError(KorvoError):
    """Requested RPC method is not registered."""


class SerializationError(KorvoError):
    """Payload could not be encoded or decoded."""


class ErrorCode:
    METHOD_NOT_FOUND = "METHOD_NOT_FOUND"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    EXECUTION_ERROR = "EXECUTION_ERROR"
    SERIALIZATION_ERROR = "SERIALIZATION_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class RemoteError(KorvoError):
    """Error returned by a remote Korvo dispatcher."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: Any = None,
    ) -> None:
        self.code = code
        self.message = message
        self.details = details
        # Some messages say little without the type, e.g. "0" for KeyError(0).
        exception = details.get("exception") if isinstance(details, dict) else None
        prefix = f"{exception}: " if exception and exception != message else ""
        super().__init__(f"[{code}] {prefix}{message}")


class RemoteValidationError(RemoteError):
    """Remote argument or return validation failed."""


class RemoteExecutionError(RemoteError):
    """Remote service method raised an exception."""


class RemoteMethodNotFoundError(RemoteError):
    """Remote dispatcher does not know the method."""


class RemoteSerializationError(RemoteError):
    """Remote side failed to serialize the response."""


class RemoteInternalError(RemoteError):
    """Unclassified remote framework error."""


_REMOTE_BY_CODE: dict[str, type[RemoteError]] = {
    ErrorCode.METHOD_NOT_FOUND: RemoteMethodNotFoundError,
    ErrorCode.VALIDATION_ERROR: RemoteValidationError,
    ErrorCode.EXECUTION_ERROR: RemoteExecutionError,
    ErrorCode.SERIALIZATION_ERROR: RemoteSerializationError,
    ErrorCode.INTERNAL_ERROR: RemoteInternalError,
}


def remote_error_from_payload(error: dict[str, Any]) -> RemoteError:
    """Build a typed remote exception from a response error object."""
    code = str(error.get("code") or ErrorCode.INTERNAL_ERROR)
    message = str(error.get("message") or "Remote error")
    details = error.get("details")
    cls = _REMOTE_BY_CODE.get(code, RemoteError)
    return cls(code, message, details=details)
