"""Daffi transport adapter for Korvo.

Isolates all Daffi imports so the rest of Korvo stays transport-agnostic.
Uses sync Daffi (:class:`~daffi.Service` / :class:`~daffi.Client`).

Every Korvo service is a Daffi service of the same name with one method,
``dispatch``, which takes a Korvo frame. Daffi does the rest: services on one
address share a node, each has workers of its own, and a router sends calls
only to nodes that offer the service.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from daffi import Client as DaffiClient
from daffi import Router as DaffiRouter
from daffi import SerdeFormat, TCPTransport, UnixTransport
from daffi import Service as DaffiService
from daffi import ServiceGroup as DaffiServiceGroup
from daffi._bindings import get_available_members
from daffi._rpc_proxy import RpcProxy
from daffi.exceptions import (
    InitializationError,
    RemoteCallError,
    TransmissionFailure,
)
from daffi.transports import Transport, TransportArg

from korvo.dispatcher import dispatch
from korvo.protocol.exceptions import ErrorCode, RemoteMethodNotFoundError

__all__ = [
    "TCPTransport",
    "UnixTransport",
    "Transport",
    "TransportArg",
    "run_service",
    "join_services",
    "offered_services",
    "start_router",
    "connect_caller",
    "pin",
    "call_dispatch",
]

_METHOD_SUFFIX = f".{dispatch.__name__}"

Hook = Callable[[str], Any]


def run_service(
    service_name: str,
    *,
    mode: str,
    transport: TransportArg,
    on_added: Hook | None = None,
    on_removed: Hook | None = None,
    **settings: Any,
) -> tuple[DaffiService, Any]:
    """Run *service_name* and return ``(daffi service, its node)``.

    *mode* is ``"service"`` to listen on *transport*, or ``"worker"`` to
    connect to the router there.

    Raises:
        ValueError: If a node with other settings listens there already.
    """
    service = DaffiService(service_name, callbacks=[dispatch])
    if on_added is not None:
        service.on_member_added(on_added)
    if on_removed is not None:
        service.on_member_removed(on_removed)
    run = service.start if mode == "service" else service.connect_to_router
    try:
        run(transport, **settings)
    except InitializationError as exc:
        if "run with a different" in str(exc):
            raise ValueError(str(exc)) from None
        raise
    return service, service._daffi_node


def join_services(services: list[DaffiService]) -> None:
    """Block until the nodes of *services* are stopped."""
    DaffiServiceGroup(*services).join()


def offered_services(conn: Any) -> list[str]:
    """Names of the Korvo services offered by the peers of *conn*."""
    return sorted(
        {
            name.removesuffix(_METHOD_SUFFIX)
            for member in get_available_members(conn.client._conn_num)
            for name in member.get("methods") or ()
            if name.endswith(_METHOD_SUFFIX)
        }
    )


def start_router(*, transport: TransportArg, **kwargs: Any) -> DaffiRouter:
    """Start a Daffi ``Router``."""
    router = DaffiRouter()
    router.start(transport, **kwargs)
    return router


def connect_caller(
    *,
    transport: Transport,
    app_name: str | None = None,
    **kwargs: Any,
) -> tuple[DaffiClient, Any]:
    """Connect a caller client."""
    client = DaffiClient(client_name=app_name)
    conn = client.connect(transport, **kwargs)
    return client, conn


class _Pinned:
    """Replaces the turns that copies of a service take."""

    def __init__(self, node_name: str) -> None:
        self._node_name = node_name

    def send(self, _conn_num: int, _method: str, send: Callable[[str], Any]) -> Any:
        return send(self._node_name)


def pin(conn: Any, node_name: str) -> None:
    """Send every call of *conn*, a router connection, to one node."""
    conn._turns = _Pinned(node_name)


def call_dispatch(
    conn: Any,
    service_name: str,
    frame: bytes,
    *,
    timeout: float | None = None,
) -> bytes:
    """Send an opaque frame to a peer that hosts *service_name*. Behind a
    router, several peers that do take turns.

    Raises:
        RemoteMethodNotFoundError: If no connected peer hosts it.
    """
    unknown = RemoteMethodNotFoundError(
        ErrorCode.METHOD_NOT_FOUND, f"Service {service_name!r} is not connected"
    )
    if not service_name or "," in service_name:
        raise unknown  # Daffi refuses such a name.
    call = conn.rpc(service_name, serde=SerdeFormat.OPAQUE, timeout=timeout).dispatch
    try:
        try:
            result = call(frame)
        except TransmissionFailure as exc:
            # A listening service does not tell connected clients about
            # services that join it later; only a handshake does.
            if not _is_unknown(exc) or conn.client._conn_type != "service":
                raise
            RpcProxy._process_client_handshake(conn.client._conn_num, [])
            result = call(frame)
    except (TransmissionFailure, RemoteCallError) as exc:
        if not _is_unknown(exc):
            raise
        raise unknown from None
    if isinstance(result, memoryview):
        return result.tobytes()
    if isinstance(result, bytearray):
        return bytes(result)
    if isinstance(result, bytes):
        return result
    if isinstance(result, str):
        return result.encode("utf-8")
    raise TypeError(f"Unexpected dispatch result type: {type(result)!r}")


def _is_unknown(exc: Exception) -> bool:
    """Whether a call failed because nobody offers the service (any more)."""
    if isinstance(exc, TransmissionFailure):
        return "ReceiverNotFound" in str(exc)
    # Raised by the Daffi node of a service that stopped: ``dispatch`` itself
    # reports every error in its response.
    return type(exc).__name__ == "LookupError"
