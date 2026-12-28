"""Router that connects services running in separate processes."""

from __future__ import annotations

from typing import Any

from daffi.transports import TransportArg

from korvo.runtime import RUNNING
from korvo.transports import daffi as daffi_transport


class Router:
    """One address for services that run in separate processes::

        router = Router()
        router.start(TCPTransport("127.0.0.1", 6000))
        router.join()

    Services join with ``connect_to_router`` and clients with
    ``Client.connect``. Each call goes to a process that hosts the service.
    :class:`~korvo.docs.Docs` served by the same process show all of them.
    """

    def __init__(self) -> None:
        self._node: Any | None = None

    def start(
        self,
        transport: TransportArg,
        *,
        app_name: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Listen on *transport*, or on each of a list of transports."""
        if self._node is not None:
            raise RuntimeError("Router is already running")
        self._node = daffi_transport.start_router(
            transport=transport, app_name=app_name, **kwargs
        )
        RUNNING.register_router(transport, self._node)

    def join(self) -> None:
        """Block until the router is stopped."""
        if self._node is None:
            raise RuntimeError("Router is not running")
        self._node.join()

    def stop(self) -> None:
        """Stop the router, which disconnects its services and clients."""
        node, self._node = self._node, None
        if node is not None:
            RUNNING.unregister_router(node)
            node.stop()
