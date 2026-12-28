"""Daffi transport adapter for Korvo.

Isolates all Daffi imports so the rest of Korvo stays transport-agnostic.
Uses sync Daffi (:class:`~daffi.Service` / :class:`~daffi.Client`).
"""

from __future__ import annotations

import threading
from typing import Any

from daffi import Client as DaffiClient
from daffi import Router as DaffiRouter
from daffi import SerdeFormat, TCPTransport, UnixTransport
from daffi import Service as DaffiService
from daffi._bindings import get_available_members
from daffi._rpc_proxy import RpcProxy
from daffi.exceptions import DaffiError, TransmissionFailure
from daffi.registry._executor_registry import EXECUTOR_REGISTRY
from daffi.transports import Transport, TransportArg

from korvo.dispatcher import DISPATCHER
from korvo.protocol.exceptions import ErrorCode, RemoteMethodNotFoundError

__all__ = [
    "TCPTransport",
    "UnixTransport",
    "Transport",
    "TransportArg",
    "offer_service",
    "withdraw_service",
    "offered_services",
    "start_independent_service",
    "start_router",
    "connect_worker",
    "connect_caller",
    "call_dispatch",
]

# Both callback names invoke the same ``_dispatch``. They exist because Daffi
# routes by callback name and Korvo has two connection modes (see
# ``offer_service`` / ``call_dispatch``).
_DISPATCH = "dispatch"
_SERVICE_PREFIX = "dispatch:"
_register_lock = threading.Lock()


def _dispatch(request: bytes) -> bytes:
    """Run one Korvo RPC frame. Shared by every offered callback name."""
    return DISPATCHER.dispatch(request)


def offer_service(service_name: str) -> None:
    """Offer *service_name* on every Daffi node of this process.

    Registers two callback names, both bound to :func:`_dispatch`:

    * ``dispatch`` — shared entry point for **direct** client→service links.
      The service is the only peer; the method name lives in the frame, so one
      callback is enough for every service this process hosts.
    * ``dispatch:<service_name>`` — **per-service** name for **router** mode.
      The router advertises each peer's callbacks to members, so it can send
      ``users`` calls only to peers that offer ``dispatch:users``, and clients
      can discover which services exist (see :func:`offered_services`).

    Several processes may offer the same ``service_name`` on one router. Daffi
    then round-robins among those peers. Within a single process, starting a
    second service with that name is refused (see ``Service._check_name``).
    """
    with _register_lock:
        for name in (_DISPATCH, _SERVICE_PREFIX + service_name):
            existing = EXECUTOR_REGISTRY.get(name)
            if existing is not None:
                if existing.func is _dispatch:
                    continue
                EXECUTOR_REGISTRY.unregister(name)
            EXECUTOR_REGISTRY.register(name, _dispatch)


def withdraw_service(service_name: str, workers: list[DaffiClient]) -> None:
    """Stop offering *service_name* and tell the routers of *workers*.

    Only ``dispatch:<service_name>`` is removed. The shared ``dispatch``
    callback stays registered while this process still hosts other services.
    Each worker re-handshakes so its router drops the withdrawn name from the
    membership list used by other clients.
    """
    with _register_lock:
        EXECUTOR_REGISTRY.unregister(_SERVICE_PREFIX + service_name)
    for node in workers:
        try:
            RpcProxy._process_client_handshake(node._conn_num, node._exposed_names())
        except DaffiError:
            pass  # Its router is gone, and with it the old list.


def offered_services(conn: Any) -> list[str]:
    """Names of the services offered by the peers of *conn*.

    Built from membership callbacks that start with ``dispatch:``. The shared
    ``dispatch`` name is ignored here: it does not identify a service.
    """
    return sorted(
        {
            name.removeprefix(_SERVICE_PREFIX)
            for member in get_available_members(conn.client._conn_num)
            for name in member.get("methods") or ()
            if name.startswith(_SERVICE_PREFIX)
        }
    )


def start_independent_service(
    *,
    transport: TransportArg,
    app_name: str | None = None,
    **kwargs: Any,
) -> DaffiService:
    """Start a Daffi ``Service`` that exposes the offered services."""
    service = DaffiService(
        app_name=app_name,
        transport=transport,
        **kwargs,
    )
    service.start()
    return service


def start_router(
    *,
    transport: TransportArg,
    app_name: str | None = None,
    **kwargs: Any,
) -> DaffiRouter:
    """Start a Daffi ``Router``."""
    router = DaffiRouter(app_name=app_name, transport=transport, **kwargs)
    router.start()
    return router


def connect_worker(
    *,
    transport: Transport,
    app_name: str | None = None,
    **kwargs: Any,
) -> tuple[DaffiClient, Any]:
    """Connect as a Daffi worker client that exposes the offered services."""
    client = DaffiClient(
        app_name=app_name,
        transport=transport,
        **kwargs,
    )
    conn = client.connect()
    return client, conn


def connect_caller(
    *,
    transport: Transport,
    app_name: str | None = None,
    **kwargs: Any,
) -> tuple[DaffiClient, Any]:
    """Connect a caller client.

    It offers no callbacks: in a process that also hosts services, a router
    would otherwise send other callers' requests to this connection.
    """
    kwargs.setdefault("callbacks", ())
    client = DaffiClient(
        app_name=app_name,
        transport=transport,
        **kwargs,
    )
    conn = client.connect()
    return client, conn


def call_dispatch(
    conn: Any,
    service_name: str,
    frame: bytes,
    *,
    timeout: float | None = None,
    receiver: str | None = None,
) -> bytes:
    """Send an opaque frame to a peer that hosts *service_name*.

    Chooses the Daffi callback from the connection type:

    * Direct (client connected to a standalone service): call ``dispatch``.
      A Daffi service is the only peer and does not reliably advertise services
      added after the client connected, so the shared name is used.
    * Via a router: call ``dispatch:<service_name>``. The router picks a peer
      that offers that callback; if several do, Daffi round-robins among them.
      Pass *receiver* to pin one peer by Daffi app name instead.

    Raises:
        RemoteMethodNotFoundError: If no connected peer hosts it.
    """
    rpc = conn.rpc(serde=SerdeFormat.OPAQUE, timeout=timeout, receiver=receiver)
    direct = conn.client._conn_type == "service"
    callback = _DISPATCH if direct else _SERVICE_PREFIX + service_name
    try:
        result = getattr(rpc, callback)(frame)
    except TransmissionFailure as exc:
        if "ReceiverNotFound" not in str(exc):
            raise
        raise RemoteMethodNotFoundError(
            ErrorCode.METHOD_NOT_FOUND, f"Service {service_name!r} is not connected"
        ) from None
    if isinstance(result, memoryview):
        return result.tobytes()
    if isinstance(result, bytearray):
        return bytes(result)
    if isinstance(result, bytes):
        return result
    if isinstance(result, str):
        return result.encode("utf-8")
    raise TypeError(f"Unexpected dispatch result type: {type(result)!r}")
