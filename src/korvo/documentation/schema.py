"""RPC schema export built from the process registry (+ optional live endpoints)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, get_args, get_origin

from korvo.documentation.docstrings import clean_docstring, first_line
from korvo.registry.method import MethodDefinition
from korvo.registry.registry import REGISTRY, ServiceRegistry

if TYPE_CHECKING:
    from korvo.runtime import RunningServices


def build_rpc_schema(
    registry: ServiceRegistry | None = None,
    *,
    running: RunningServices | None = None,
    info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a JSON-serializable RPC schema from the service registry.

    When *running* is provided, each service section includes live connection
    metadata (host, port, mode, transport, …) for the Docs UI. *info* is the
    title, summary, description and version given to :class:`~korvo.docs.Docs`.

    Service and method descriptions come from their docstrings.
    """
    reg = registry or REGISTRY
    services: dict[str, Any] = {}

    def section(name: str) -> dict[str, Any]:
        if name not in services:
            # On the class itself: ``Service``'s own docstring is not inherited.
            service = reg.get_service(name)
            doc = clean_docstring(type(service).__doc__) if service else None
            services[name] = {
                "name": name,
                "summary": first_line(doc),
                "description": doc,
                "methods": {},
                "endpoint": None,
            }
        return services[name]

    for method in reg.list_methods():
        entry = section(method.service_name)
        entry["methods"][method.name] = _method_schema(method)

    if running is not None:
        for endpoint in running.list():
            section(endpoint.service_name)["endpoint"] = endpoint.to_dict()

    return {
        "korvo": "0.1",
        "info": info or {},
        "services": services,
    }


def _method_schema(method: MethodDefinition) -> dict[str, Any]:
    doc = clean_docstring(method.doc)
    return {
        "name": method.name,
        "qualified_name": method.qualified_name,
        "summary": first_line(doc),
        "description": doc,
        "async": method.is_async,
        "python_qualname": method.python_qualname,
        "parameters": [
            {
                "name": p.name,
                "type": _type_name(p.annotation),
                "required": not p.has_default,
                "default": None if not p.has_default else _json_default(p.default),
                "schema": _json_schema(p.adapter),
            }
            for p in method.parameters
        ],
        "returns": {
            "type": _type_name(method.return_annotation),
            "schema": _json_schema(method.return_adapter),
        },
    }


def _type_name(annotation: Any) -> str | None:
    if annotation is None or annotation is Any:
        return None
    origin = get_origin(annotation)
    if origin is not None:
        args = ", ".join(_type_name(a) or "Any" for a in get_args(annotation))
        origin_name = getattr(origin, "__name__", str(origin))
        return f"{origin_name}[{args}]"
    return getattr(annotation, "__name__", str(annotation))


def _json_schema(adapter: Any) -> dict[str, Any] | None:
    if adapter is None:
        return None
    try:
        return adapter.json_schema()
    except Exception:  # noqa: BLE001
        return None


def _json_default(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return model_dump(mode="json")
    return repr(value)
