"""Process-wide tracking of started Korvo services (for Docs / Swagger)."""

from __future__ import annotations

import threading
from dataclasses import asdict, dataclass
from typing import Any

from daffi import TCPTransport, UnixTransport
from daffi.transports import Transport, TransportArg


@dataclass(frozen=True, slots=True)
class ServiceEndpoint:
    """How a started service is reachable (for Docs UI / Try-it)."""

    service_name: str
    mode: str  # "service" | "worker"
    host: str | None = None
    port: int | None = None
    path: str | None = None
    tls: bool = False
    app_name: str | None = None
    transport_summary: str = ""
    transport_kind: str = ""  # "tcp" | "unix" | "udp" | …

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RunningServices:
    """Korvo services and routers of this process that are started."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._endpoints: dict[str, ServiceEndpoint] = {}
        self._nodes: dict[str, Any] = {}
        self._transports: dict[str, TransportArg] = {}
        self._routers: list[tuple[TransportArg, Any]] = []

    def clear(self) -> None:
        with self._lock:
            self._endpoints.clear()
            self._nodes.clear()
            self._transports.clear()
            self._routers.clear()

    def register(
        self,
        service_name: str,
        *,
        mode: str,
        transport: TransportArg,
        node: Any,
        app_name: str | None = None,
    ) -> ServiceEndpoint:
        endpoint = describe_transport(
            service_name,
            mode=mode,
            transport=transport,
            app_name=app_name,
        )
        with self._lock:
            self._endpoints[service_name] = endpoint
            self._nodes[service_name] = node
            self._transports[service_name] = transport
        return endpoint

    def unregister(self, service_name: str) -> None:
        with self._lock:
            self._endpoints.pop(service_name, None)
            self._nodes.pop(service_name, None)
            self._transports.pop(service_name, None)

    def register_router(self, transport: TransportArg, node: Any) -> None:
        with self._lock:
            self._routers.append((transport, node))

    def unregister_router(self, node: Any) -> None:
        with self._lock:
            self._routers = [entry for entry in self._routers if entry[1] is not node]

    def routers(self) -> list[tuple[TransportArg, Any]]:
        """``(transport, daffi node)`` of every started router."""
        with self._lock:
            return [*self._routers]

    def get(self, service_name: str) -> ServiceEndpoint | None:
        return self._endpoints.get(service_name)

    def target(
        self, service_name: str
    ) -> tuple[ServiceEndpoint, TransportArg, Any] | None:
        """``(endpoint, transport, daffi node)`` of a running service."""
        with self._lock:
            endpoint = self._endpoints.get(service_name)
            if endpoint is None:
                return None
            return endpoint, self._transports[service_name], self._nodes[service_name]

    def list(self) -> list[ServiceEndpoint]:
        with self._lock:
            return list(self._endpoints.values())

    def nodes(self) -> list[Any]:
        with self._lock:
            return list(self._nodes.values())


def describe_transport(
    service_name: str,
    *,
    mode: str,
    transport: TransportArg,
    app_name: str | None = None,
) -> ServiceEndpoint:
    primary = _primary_transport(transport)
    if isinstance(primary, TCPTransport):
        host = primary.host
        return ServiceEndpoint(
            service_name=service_name,
            mode=mode,
            host=host,
            port=primary.port,
            tls=bool(primary.tls),
            app_name=app_name,
            transport_summary=f"tcp://{host}:{primary.port}"
            + (" (tls)" if primary.tls else ""),
            transport_kind="tcp",
        )
    if isinstance(primary, UnixTransport):
        return ServiceEndpoint(
            service_name=service_name,
            mode=mode,
            path=primary.path,
            app_name=app_name,
            transport_summary=f"unix://{primary.path}",
            transport_kind="unix",
        )

    # Duck-typed UDP / future transports that have a host and a port.
    host = getattr(primary, "host", None)
    port = getattr(primary, "port", None)
    kind = type(primary).__name__.removesuffix("Transport").lower() or "unknown"
    if isinstance(host, str) and isinstance(port, int):
        return ServiceEndpoint(
            service_name=service_name,
            mode=mode,
            host=host,
            port=port,
            tls=bool(getattr(primary, "tls", False)),
            app_name=app_name,
            transport_summary=f"{kind}://{host}:{port}",
            transport_kind=kind,
        )
    return ServiceEndpoint(
        service_name=service_name,
        mode=mode,
        app_name=app_name,
        transport_summary=repr(primary),
        transport_kind=kind,
    )


def _primary_transport(transport: TransportArg) -> Transport:
    if isinstance(transport, (list, tuple)):
        if not transport:
            raise ValueError("transport list is empty")
        return transport[0]
    return transport


RUNNING = RunningServices()
