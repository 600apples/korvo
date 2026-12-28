"""One Daffi node per address, shared by every service started on it.

``dispatch`` finds the service by name, so one node can serve any number of
them. The first service on an address opens the node, later ones join it, and
it is closed when the last one stops.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from typing import Any

from daffi import UnixTransport
from daffi.transports import Transport, TransportArg

from korvo.transports import daffi as daffi_transport

Hook = Callable[[str], Any]

_lock = threading.Lock()
_nodes: list[SharedNode] = []


class SharedNode:
    """A running Daffi node and the services that use it."""

    def __init__(
        self,
        mode: str,
        transports: list[Transport],
        settings: dict[str, Any],
        node: Any,
        conn: Any = None,
    ) -> None:
        self.mode = mode
        self.settings = settings
        self.node = node
        self.conn = conn
        self.transports = {_address(t): _options(t) for t in transports}
        self._users: dict[Any, tuple[Hook | None, Hook | None]] = {}
        node.on_member_added(lambda name: self._call_hooks(0, name))
        node.on_member_removed(lambda name: self._call_hooks(1, name))

    @property
    def alive(self) -> bool:
        """False once stopped by a signal or disconnected from its router."""
        return self.node._conn_num is not None and not self.node._disconnected

    def differences(
        self, transports: list[Transport], settings: dict[str, Any]
    ) -> list[str]:
        """What a new service asks for that this node was not started with."""
        wanted = {_address(t): _options(t) for t in transports}
        found = [] if wanted.keys() == self.transports.keys() else ["transport"]
        for address in wanted.keys() & self.transports.keys():
            mine, theirs = self.transports[address], wanted[address]
            found += [k.lstrip("_") for k in theirs if theirs[k] != mine.get(k)]
        for name, value in settings.items():
            actual = (
                self.node.app_name if name == "app_name" else self.settings.get(name)
            )
            if value != actual:
                found.append(name)
        return sorted(set(found))

    def _call_hooks(self, index: int, name: str) -> None:
        error = None
        for hooks in list(self._users.values()):
            if hooks[index] is None:
                continue
            try:
                hooks[index](name)
            except Exception as exc:  # noqa: BLE001 — the others still get the event
                error = error or exc
        if error is not None:
            raise error


def acquire(
    user: Any,
    *,
    mode: str,
    transport: TransportArg,
    settings: dict[str, Any],
    on_added: Hook | None = None,
    on_removed: Hook | None = None,
) -> SharedNode:
    """Return the node for *transport*, starting it if there is none yet.

    *settings* are the Daffi arguments; ``None`` means "not specified".
    """
    transports = list(transport) if isinstance(transport, (list, tuple)) else [transport]
    settings = {k: v for k, v in settings.items() if v is not None}
    with _lock:
        shared = _find(mode, transports, settings)
        if shared is None:
            if mode == "service":
                node, conn = (
                    daffi_transport.start_independent_service(
                        transport=transport, **settings
                    ),
                    None,
                )
            else:
                node, conn = daffi_transport.connect_worker(
                    transport=transport, **settings
                )
            shared = SharedNode(mode, transports, settings, node, conn)
            _nodes.append(shared)
        shared._users[user] = (on_added, on_removed)
        return shared


def release(user: Any, shared: SharedNode) -> None:
    """Leave the node; the last service to leave stops it."""
    with _lock:
        shared._users.pop(user, None)
        if shared._users:
            return
        if shared in _nodes:
            _nodes.remove(shared)
        shared.node.stop()


def withdraw(service_name: str) -> None:
    """Tell routers that this process no longer hosts *service_name*."""
    with _lock:
        workers = [s.node for s in _nodes if s.mode == "worker" and s.alive]
    daffi_transport.withdraw_service(service_name, workers)


def _find(
    mode: str, transports: list[Transport], settings: dict[str, Any]
) -> SharedNode | None:
    addresses = {_address(t) for t in transports}
    for shared in _nodes:
        if shared.mode != mode or not shared.alive:
            continue
        if not addresses & shared.transports.keys():
            continue
        differences = shared.differences(transports, settings)
        if not differences:
            return shared
        if mode == "service":
            where = ", ".join(t.describe() for t in transports)
            raise ValueError(
                f"A service is already running on {where} with a different "
                f"{', '.join(differences)}. Services on one address share one "
                "Daffi node: use the same settings, leave them out, or pick "
                "another address."
            )
        # A router takes any number of connections, so open another one.
    return None


def _address(transport: Transport) -> tuple[Any, ...]:
    if isinstance(transport, UnixTransport):
        return ("unix", os.path.abspath(transport.path))
    host, port = getattr(transport, "host", None), getattr(transport, "port", None)
    # Port 0 means "any free port", a different one for each transport object.
    return (type(transport).__name__, host, port, None if port else id(transport))


def _options(transport: Transport) -> dict[str, Any]:
    """Everything but the address: TLS material, WebSocket origins, …"""
    return {
        k: v for k, v in vars(transport).items() if k not in ("host", "port", "path")
    }
