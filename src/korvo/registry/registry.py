"""Process-wide registry of Korvo service instances and methods."""

from __future__ import annotations

import inspect
import threading
from typing import TYPE_CHECKING, Any, Iterable

from korvo.registry.method import MethodDefinition, build_method_definition

if TYPE_CHECKING:
    from korvo.service import Service

# Methods that must never be exposed as RPC endpoints / schema entries.
_LIFECYCLE_METHODS = frozenset(
    {
        "start",
        "stop",
        "join",
        "connect_to_router",
        "service_name",
        # Membership hooks -> Daffi on_member_added / on_member_removed.
        "on_client_connect",
        "on_client_disconnect",
    }
)


class ServiceRegistry:
    """Maps fully-qualified method ids to :class:`MethodDefinition` objects."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._methods: dict[str, MethodDefinition] = {}
        self._services: dict[str, Any] = {}

    def clear(self) -> None:
        """Remove all registered services and methods (tests)."""
        with self._lock:
            self._methods.clear()
            self._services.clear()

    def register_service(self, service: Service) -> list[MethodDefinition]:
        """Register *service* and all of its public RPC methods.

        Re-registering the same ``service_name`` replaces the previous instance
        and its methods.
        """
        service_name = getattr(service, "service_name", None) or type(service).__name__
        if not isinstance(service_name, str) or not service_name:
            raise ValueError(
                f"{type(service).__name__} resolved to an empty service_name"
            )

        methods = discover_service_methods(service)
        with self._lock:
            self._unregister_service_unlocked(service_name)
            self._services[service_name] = service
            for method in methods:
                if method.qualified_name in self._methods:
                    raise ValueError(
                        f"Method {method.qualified_name!r} is already registered"
                    )
                # Bind the instance method so dispatch does not pass service twice.
                bound = getattr(service, method.name)
                method.callable = bound
                self._methods[method.qualified_name] = method
        return methods

    def unregister_service(self, service_name: str) -> None:
        """Remove a service and its methods."""
        with self._lock:
            self._unregister_service_unlocked(service_name)

    def _unregister_service_unlocked(self, service_name: str) -> None:
        self._services.pop(service_name, None)
        to_delete = [
            key
            for key, method in self._methods.items()
            if method.service_name == service_name
        ]
        for key in to_delete:
            del self._methods[key]

    def get_method(self, qualified_name: str) -> MethodDefinition | None:
        return self._methods.get(qualified_name)

    def get_service(self, service_name: str) -> Any | None:
        return self._services.get(service_name)

    def list_methods(self) -> list[MethodDefinition]:
        with self._lock:
            return list(self._methods.values())

    def list_services(self) -> list[str]:
        with self._lock:
            return list(self._services.keys())

    def items(self) -> Iterable[tuple[str, MethodDefinition]]:
        with self._lock:
            return list(self._methods.items())


def discover_service_methods(service: Service) -> list[MethodDefinition]:
    """Discover public methods on a service instance that should be RPC-exposed."""
    from korvo.service import Service as ServiceBase

    cls = type(service)
    service_name = service.service_name or cls.__name__
    methods: list[MethodDefinition] = []
    seen: set[str] = set()

    for base in cls.__mro__:
        if base is ServiceBase or base is object:
            break
        for name, obj in base.__dict__.items():
            if name in seen:
                continue
            seen.add(name)
            if name.startswith("_") or name in _LIFECYCLE_METHODS:
                continue
            func = obj
            if isinstance(obj, staticmethod):
                func = obj.__func__
            elif isinstance(obj, classmethod):
                continue
            if not inspect.isfunction(func):
                continue
            methods.append(
                build_method_definition(
                    service_name=service_name,
                    name=name,
                    func=func,
                    owner=cls,
                )
            )
    methods.sort(key=lambda m: m.name)
    return methods


# Process-wide singleton used by dispatcher and Service lifecycle.
REGISTRY = ServiceRegistry()
