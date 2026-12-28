"""Start, join and stop several services at once."""

from __future__ import annotations

from typing import Any

from daffi.transports import Transport, TransportArg

from korvo.service import Service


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
        app_name: str | None = None,
        workers: int = 1,
        **kwargs: Any,
    ) -> None:
        """Start every service on *transport*, sharing one node.

        *workers* is forwarded to each service (see :meth:`Service.start`).
        """
        self._require_stopped()
        for service in self.services:
            service.start(
                transport, app_name=app_name, workers=workers, **kwargs
            )

    def connect_to_router(
        self,
        transport: Transport,
        *,
        app_name: str | None = None,
        workers: int = 1,
        **kwargs: Any,
    ) -> Any:
        """Connect every service to a router, sharing one connection.

        *workers* is forwarded to each service (see
        :meth:`Service.connect_to_router`).
        """
        self._require_stopped()
        for service in self.services:
            conn = service.connect_to_router(
                transport, app_name=app_name, workers=workers, **kwargs
            )
        return conn

    def join(self) -> None:
        """Block until the services are stopped."""
        # Collected first: stop() in another thread clears them.
        nodes = [s._transport for s in self.services if s._transport is not None]
        if not nodes:
            raise RuntimeError("No service in the group is running")
        for node in dict.fromkeys(nodes):
            node.join()

    def stop(self) -> None:
        """Stop every service."""
        for service in self.services:
            service.stop()

    def _require_stopped(self) -> None:
        # Checked before starting any, so a mistake does not start only some.
        running = [s.service_name for s in self.services if s.mode is not None]
        if running:
            raise RuntimeError(f"Already running: {', '.join(running)}")
