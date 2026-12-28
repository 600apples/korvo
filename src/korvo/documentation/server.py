"""HTTP server for the Docs: the UI page, the schema and Try-it calls."""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from typing import Any
from urllib.parse import urlparse

from korvo.documentation.docstrings import markdown_to_html
from korvo.documentation.proxy import WILDCARD_HOSTS, call_service, router_services
from korvo.documentation.schema import build_rpc_schema
from korvo.registry.registry import REGISTRY, ServiceRegistry
from korvo.runtime import RUNNING, RunningServices

_UI_TEMPLATE = (resources.files("korvo.documentation") / "ui.html").read_text(
    encoding="utf-8"
)

_lock = threading.Lock()
_servers: dict[tuple[str, int], "_SwaggerServer"] = {}


def render_page(info: dict[str, Any]) -> bytes:
    """Fill the page header from the arguments given to ``Docs``."""
    version, description = info.get("version"), info.get("description")
    values = {
        "title": escape(info.get("title") or "Korvo"),
        "summary": escape(info.get("summary") or ""),
        "version": f'<span class="version">{escape(version)}</span>' if version else "",
        "description": f'<div class="info md">{markdown_to_html(description)}</div>'
        if description
        else "",
    }
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: values[m[1]], _UI_TEMPLATE)
    return page.encode("utf-8")


def docs_schema(
    registry: ServiceRegistry, running: RunningServices, info: dict[str, Any]
) -> dict[str, Any]:
    """Schema of this process's services and those connected to its routers."""
    schema = build_rpc_schema(registry, running=running, info=info)
    services = schema["services"]
    for name, service in router_services(running).items():
        if name not in services or services[name]["endpoint"] is None:
            services[name] = service
    return schema


def ui_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Add the descriptions rendered as HTML, which the page shows."""
    for service in schema["services"].values():
        for item in (service, *service["methods"].values()):
            item["description_html"] = markdown_to_html(item["description"])
    return schema


class _SwaggerHandler(BaseHTTPRequestHandler):
    registry: ServiceRegistry = REGISTRY
    running: RunningServices = RUNNING
    info: dict[str, Any] = {}
    page: bytes = b""
    # Host names this server may be addressed by; ``None`` accepts any.
    allowed_hosts: frozenset[str] | None = None

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/", "/docs", "/docs/"):
            self._send(200, "text/html; charset=utf-8", self.page)
            return
        if path in ("/schema.json", "/schema"):
            try:
                schema = docs_schema(self.registry, self.running, self.info)
            except Exception as exc:  # noqa: BLE001 — shown on the page
                self._send_json(502, {"code": "INTERNAL_ERROR", "message": str(exc)})
                return
            self._send_json(200, ui_schema(schema))
            return
        self._send(404, "text/plain; charset=utf-8", b"Not found")

    def do_POST(self) -> None:  # noqa: N802
        """``POST /call`` with ``{"method": "service.name", "params": {…}}``."""
        try:
            raw = self.rfile.read(max(0, int(self.headers.get("Content-Length") or 0)))
        except ValueError:
            self._send_error(400, "Invalid Content-Length")
            return
        if urlparse(self.path).path != "/call":
            self._send_error(404, "Not found")
            return

        # Any web page can post a form or plain text to this address, but not
        # JSON (the browser asks first, and this server never agrees). The
        # Host check stops a page whose own domain was pointed at this machine.
        if self.headers.get_content_type() != "application/json":
            self._send_error(415, "Content-Type must be application/json")
            return
        if self.allowed_hosts is not None:
            host = urlparse(f"//{self.headers.get('Host', '')}").hostname
            if host not in self.allowed_hosts:
                self._send_error(403, f"Host {host!r} is not allowed")
                return

        try:
            request = json.loads(raw)
            method, params = request["method"], request.get("params", {})
            valid = isinstance(method, str) and isinstance(params, dict)
        except (ValueError, TypeError, KeyError, AttributeError):
            valid = False
        if not valid:
            self._send_error(
                400, 'Body must be {"method": "service.name", "params": {...}}'
            )
            return
        self._send_json(*call_service(self.running, method, params))

    def _send_error(self, status: int, message: str) -> None:
        self._send_json(status, {"code": "BAD_REQUEST", "message": message})

    def _send_json(self, status: int, value: Any) -> None:
        text = json.dumps(_displayed(value), indent=2, ensure_ascii=False)
        self._send(
            status,
            "application/json; charset=utf-8",
            # A lone surrogate becomes a \uXXXX escape, which is valid JSON.
            text.encode("utf-8", "backslashreplace"),
        )

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def _displayed(value: Any) -> Any:
    """*value* with text for what JSON has no type for: bytes, datetimes, …"""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        # Dict keys may be anything hashable, e.g. bytes or tuples.
        return {_displayed_key(key): _displayed(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_displayed(item) for item in value]
    if isinstance(value, bytes):
        return value.decode("utf-8", "backslashreplace")
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _displayed_key(key: Any) -> Any:
    key = _displayed(key)
    return str(key) if isinstance(key, list) else key


class _SwaggerServer:
    def __init__(
        self,
        host: str,
        port: int,
        registry: ServiceRegistry,
        running: RunningServices,
        info: dict[str, Any],
    ) -> None:
        handler = type(
            "BoundSwaggerHandler",
            (_SwaggerHandler,),
            {
                "registry": registry,
                "running": running,
                "info": info,
                "page": render_page(info),
                "allowed_hosts": None
                if host in WILDCARD_HOSTS
                else frozenset({host.lower(), "127.0.0.1", "localhost", "::1"}),
            },
        )
        self.host = host
        self.port = port
        self._httpd = ThreadingHTTPServer((host, port), handler)
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name=f"korvo-docs-{host}:{port}",
            daemon=True,
        )

    @property
    def url(self) -> str:
        display_host = "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host
        return f"http://{display_host}:{self.port}/docs"

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)


def serve_swagger(
    *,
    host: str = "127.0.0.1",
    port: int = 8000,
    registry: ServiceRegistry | None = None,
    running: RunningServices | None = None,
    info: dict[str, Any] | None = None,
) -> str:
    """Start the Swagger-style RPC UI in a background thread."""
    reg = registry or REGISTRY
    run = running or RUNNING
    key = (host, port)
    with _lock:
        existing = _servers.get(key)
        if existing is not None:
            return existing.url
        server = _SwaggerServer(host, port, reg, run, info or {})
        server.start()
        _servers[key] = server
        return server.url


def stop_swagger(*, host: str = "127.0.0.1", port: int = 8000) -> None:
    key = (host, port)
    with _lock:
        server = _servers.pop(key, None)
    if server is not None:
        server.stop()


def stop_all_swagger() -> None:
    with _lock:
        servers = list(_servers.values())
        _servers.clear()
    for server in servers:
        server.stop()
