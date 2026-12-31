"""Korvo Service base class."""

from __future__ import annotations

import inspect
from typing import Any

from daffi.transports import Transport, TransportArg

from korvo._async_bridge import invoke_maybe_async
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING
from korvo.transports import daffi as daffi_transport


class Service:
    """Base class for typed Korvo RPC services.

    ``service_name`` defaults to the subclass name; override to set a stable
    public identity (e.g. ``"users"``). ``__init__`` is all yours: it may take
    any arguments and need not call ``super().__init__()``.

    RPC methods may be sync or ``async def``. When a service starts, Korvo
    registers dispatch callbacks automatically. By default callbacks run
    sequentially (``workers=1``); ``workers`` greater than ``1`` enables
    parallel processing with a thread pool.

    Services started on the same transport share one node, but never their
    workers; it runs until the last of them stops. Use :class:`~korvo.group.ServiceGroup` to start, join
    and stop several at once, and :class:`~korvo.docs.Docs` for a Docs UI.

    Optional membership hooks (not RPC, not schema)::

        def on_client_connect(self, name: str) -> None: ...
        async def on_client_disconnect(self, name: str) -> None: ...
    """

    service_name: str = ""

    # Defaults on the class, so subclasses need not call ``super().__init__()``.
    _transport: Any | None = None
    _offered: Any | None = None
    _mode: str | None = None
    _app_name: str | None = None

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        configured = cls.__dict__.get("service_name", None)
        if configured is None or configured == "":
            cls.service_name = cls.__name__

    def start(
        self,
        transport: TransportArg,
        *,
        workers: int = 1,
        **kwargs: Any,
    ) -> None:
        """Listen on *transport*, or join the services already listening there.

        Korvo registers dispatch callbacks automatically. *workers* is passed
        to Daffi: ``1`` (default) processes callbacks sequentially; a value
        greater than ``1`` enables parallel processing with a thread pool.
        They are for this service alone. Other *kwargs* (``auth_token``,
        ``serdes``, ``runtime``) go to :meth:`daffi.Service.start`.

        Raises:
            ValueError: If they were started with other settings than the ones
                given here (``auth_token``, TLS, …), or if this process already
                runs a service with the same ``service_name``.
        """
        self._attach("service", transport, {**kwargs, "workers": workers})

    def connect_to_router(
        self,
        transport: Transport,
        *,
        workers: int = 1,
        **kwargs: Any,
    ) -> None:
        """Connect to a router, which passes calls for this service on to it.

        Same callback registration and *workers* behaviour as :meth:`start`.
        Services connecting to the same router with the same settings share one
        connection. A service connected several times, e.g. from several
        processes, gets the calls in turn.
        """
        self._attach("worker", transport, {**kwargs, "workers": workers})

    def _attach(
        self, mode: str, transport: TransportArg, settings: dict[str, Any]
    ) -> None:
        if self._offered is not None:
            raise RuntimeError("Service transport is already running")
        self._check_name()
        REGISTRY.register_service(self)
        try:
            self._offered, self._transport = daffi_transport.run_service(
                self.service_name,
                mode=mode,
                transport=transport,
                on_added=self._member_hook("on_client_connect"),
                on_removed=self._member_hook("on_client_disconnect"),
                **settings,
            )
        except BaseException:
            REGISTRY.unregister_service(self.service_name)
            raise
        self._app_name = self._transport.name
        self._mode = mode
        RUNNING.register(
            self.service_name,
            mode=mode,
            transport=transport,
            node=self._transport,
            app_name=self._app_name,
        )

    def _check_name(self) -> None:
        """Refuse a second live service with this name in the same process.

        Other processes may still offer the same ``service_name`` on a shared
        router; Daffi then round-robins calls among those peers.
        """
        name = self.service_name
        if not isinstance(name, str) or not name:
            raise ValueError(f"{type(self).__name__} has an empty service_name")
        if "," in name:
            raise ValueError(f"service_name {name!r} contains a comma")
        # One whose node is gone, e.g. after losing its router, is replaced.
        other = REGISTRY.get_service(name)
        node = getattr(other, "_transport", None)
        if node is not None and node.alive:
            raise ValueError(f"Service {name!r} is already started in this process")

    def join(self) -> None:
        """Block until the underlying Daffi node is stopped.

        A node shared by several services stops with the last of them.
        """
        offered = self._offered
        if offered is None:
            raise RuntimeError("Service transport is not running")
        offered.join()

    def stop(self) -> None:
        """Unregister this service; the last one on a Daffi node stops it.

        It can be started again. Does nothing if it is not started.
        """
        offered, self._offered = self._offered, None
        self._transport = None
        self._mode = None
        if offered is None:
            return
        replaced = REGISTRY.get_service(self.service_name) not in (self, None)
        if not replaced:
            RUNNING.unregister(self.service_name)
            REGISTRY.unregister_service(self.service_name)
        offered.stop()

    @property
    def mode(self) -> str | None:
        """``'service'``, ``'worker'``, or ``None`` when not started."""
        return self._mode

    def _member_hook(self, name: str) -> Any | None:
        if not _defines_hook(type(self), name):
            return None
        return _as_sync_hook(getattr(self, name))


def _defines_hook(cls: type, name: str) -> bool:
    for base in cls.__mro__:
        if base is Service or base is object:
            return False
        if name in base.__dict__:
            return True
    return False


def _as_sync_hook(method: Any) -> Any:
    if inspect.iscoroutinefunction(method):

        def wrapper(name: str) -> None:
            invoke_maybe_async(method, name)

        wrapper.__name__ = getattr(method, "__name__", "member_hook")
        return wrapper
    return method
