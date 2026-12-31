"""Try-it calls: plain JSON in, a Daffi call to the real service, JSON out.

The Docs HTTP server runs this for ``POST /call``. Every call opens a
short-lived client with a generated name over whatever transport the service
uses, so the browser needs neither a Daffi client nor access to the service.
"""

from __future__ import annotations

import copy
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from typing import Any

from daffi import TCPTransport, UnixTransport
from daffi.transports import Transport, TransportArg

from korvo.dispatcher import SCHEMA_METHOD
from korvo.protocol.envelope import decode_response, encode_request
from korvo.protocol.exceptions import ErrorCode, RemoteMethodNotFoundError
from korvo.runtime import RunningServices
from korvo.transports import daffi as daffi_transport

WILDCARD_HOSTS = ("0.0.0.0", "::", "[::]")

_CALL_TIMEOUT = 30.0
_SCHEMA_TIMEOUT = 5.0

_HTTP_STATUS = {
    ErrorCode.METHOD_NOT_FOUND: 404,
    ErrorCode.VALIDATION_ERROR: 422,
}


def call_service(
    running: RunningServices, method: str, params: dict[str, Any]
) -> tuple[int, Any]:
    """Call ``service.method`` and return ``(HTTP status, JSON body)``.

    The service is one of this process, or connected to one of its routers.
    The body is the bare result, or ``{"code", "message", "details"?}``.
    """
    service_name = method.rpartition(".")[0]
    try:
        frame = encode_request(method, (), params)
    except Exception as exc:  # noqa: BLE001 — e.g. an integer above 64 bits
        return 400, _error(ErrorCode.SERIALIZATION_ERROR, str(exc))

    target = running.target(service_name)
    if target is not None:
        endpoint, transport, node = target
        # Other processes may host the same service behind the router.
        pinned_to = endpoint.app_name if endpoint.mode == "worker" else None
        routes = [(transport, endpoint.mode, node, pinned_to)]
    else:
        routes = [(t, "service", node, None) for t, node in running.routers()]

    for transport, mode, node, pinned_to in routes:
        try:
            with _connect(transport, mode, node) as conn:
                if pinned_to is not None:
                    daffi_transport.pin(conn, pinned_to)
                response = daffi_transport.call_dispatch(
                    conn, service_name, frame, timeout=_CALL_TIMEOUT
                )
            ok, body = decode_response(response)
        except RemoteMethodNotFoundError:
            continue  # Not connected to this router.
        except Exception as exc:  # noqa: BLE001 — shown to the user in the Docs UI
            return 502, _error(
                ErrorCode.INTERNAL_ERROR, f"Could not call {service_name!r}: {exc}"
            )
        return (200 if ok else _HTTP_STATUS.get(body["code"], 500)), body

    return 404, _error(
        ErrorCode.METHOD_NOT_FOUND, f"Service {service_name!r} is not started"
    )


def router_services(running: RunningServices) -> dict[str, dict[str, Any]]:
    """Schemas of the services connected to the routers of this process."""
    services: dict[str, dict[str, Any]] = {}
    for transport, node in running.routers():
        with _connect(transport, "service", node) as conn:
            names = daffi_transport.offered_services(conn)
            if not names:
                continue
            # Side by side, so busy services do not add up their delays.
            with ThreadPoolExecutor(max_workers=min(len(names), 16)) as pool:
                for schema in pool.map(partial(_read_schema, conn), names):
                    services.setdefault(schema["name"], schema)
    return services


def _read_schema(conn: Any, name: str) -> dict[str, Any]:
    try:
        ok, body = decode_response(
            daffi_transport.call_dispatch(
                conn,
                name,
                encode_request(f"{name}.{SCHEMA_METHOD}", (), {}),
                timeout=_SCHEMA_TIMEOUT,
            )
        )
        if ok:
            return body
        problem = body["message"]
    except Exception as exc:  # noqa: BLE001 — the other services are still shown
        problem = str(exc)
    return {
        "name": name,
        "summary": "Could not read the methods of this service",
        "description": problem,
        "methods": {},
        "endpoint": {"mode": "worker"},
    }


@contextmanager
def _connect(transport: TransportArg, mode: str, node: Any) -> Iterator[Any]:
    """A short-lived connection to *node*, which listens or connects there."""
    client, conn = daffi_transport.connect_caller(
        transport=client_transport(transport, mode=mode),
        app_name=f"korvo-docs-{uuid.uuid4().hex[:12]}",
        auth_token=getattr(node, "auth_token", None),
    )
    try:
        yield conn
    finally:
        client.stop()


def client_transport(transport: TransportArg, *, mode: str = "service") -> Transport:
    """Turn the transport a service was started with into one to connect with."""
    primary = transport[0] if isinstance(transport, (list, tuple)) else transport
    if not isinstance(primary, (TCPTransport, UnixTransport)):
        clone = copy.copy(primary)
        if getattr(clone, "host", None) in WILDCARD_HOSTS:
            clone.host = "127.0.0.1"
        return clone

    tls = {
        "tls": primary.tls,
        "cert": primary.cert,
        "key": primary.key,
        "ca": primary.ca,
        # A listener's ``ca`` checks its clients, so it says nothing about the
        # listener's own certificate. The listener is on this machine.
        "verify": primary.verify if mode == "worker" else False,
    }
    if isinstance(primary, UnixTransport):
        return UnixTransport(primary.path, **tls)
    host = "127.0.0.1" if primary.host in WILDCARD_HOSTS else primary.host
    return TCPTransport(host, primary.port, **tls)


def _error(code: str, message: str) -> dict[str, Any]:
    return {"code": code, "message": message}
