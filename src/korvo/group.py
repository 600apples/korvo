"""Start, join and stop several services at once."""

from __future__ import annotations

from typing import Any

from daffi.transports import Transport, TransportArg

from korvo.service import Service
from korvo.transports import daffi as daffi_transport


class ServiceGroup:
    """Several services handled as one::

        group = ServiceGroup(UserService(), HealthService())
        group.start(TCPTransport("127.0.0.1", 5000))
        group.join()

    Every method does the same as calling it on each service.
    """

    def __init__(self, *services: Service) -> None:
        if not services:
            raise ValueError("ServiceGroup needs at least one service")
        names = set()
        for service in services:
            if not isinstance(service, Service):
                raise TypeError(f"Expected a Service instance, got {service!r}")
            if service.service_name in names:
                raise ValueError(f"Duplicate service_name {service.service_name!r}")
            names.add(service.service_name)
        self.services = services

    def start(
        self,
        transport: TransportArg,
        *,
        workers: int = 1,
        **kwargs: Any,
    ) -> None:
        """Start every service on *transport*, sharing one node.

        Each service gets *workers* of its own (see :meth:`Service.start`).
        """
        self._require_stopped()
        for service in self.services:
            service.start(transport, workers=workers, **kwargs)

    def connect_to_router(
        self,
        transport: Transport,
        *,
        workers: int = 1,
        **kwargs: Any,
    ) -> None:
        """Connect every service to a router, sharing one connection.

        Each service gets *workers* of its own (see
        :meth:`Service.connect_to_router`).
        """
        self._require_stopped()
        for service in self.services:
            service.connect_to_router(transport, workers=workers, **kwargs)

    def join(self) -> None:
        """Block until the services are stopped."""
        # Collected first: stop() in another thread clears them.
        running = [s._offered for s in self.services if s._offered is not None]
        if not running:
            raise RuntimeError("No service in the group is running")
        daffi_transport.join_services(running)

    def stop(self) -> None:
        """Stop every service."""
        for service in self.services:
            service.stop()

    def _require_stopped(self) -> None:
        # Checked before starting any, so a mistake does not start only some.
        running = [s.service_name for s in self.services if s.mode is not None]
        if running:
            raise RuntimeError(f"Already running: {', '.join(running)}")
