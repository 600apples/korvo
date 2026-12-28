"""Central Docs / Swagger UI over every started Korvo service."""

from __future__ import annotations

from typing import Any

from korvo.documentation.docstrings import clean_docstring
from korvo.documentation.server import docs_schema, serve_swagger, stop_swagger
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING

_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 8000


class Docs:
    """Process-wide Swagger UI for all started Korvo services.

    Each service is a separate section (like an OpenAPI tag) and shows its
    mode, transport and host. Try-it posts JSON to this same HTTP server, which
    calls the service through a short-lived Daffi client, so services a browser
    cannot reach (e.g. Unix sockets) work too.

    Services keep their own lifecycle::

        UserService().start(TCPTransport("127.0.0.1", 5000))
        BillingService().connect_to_router(TCPTransport("127.0.0.1", 6000))

        docs = Docs(title="My API", version="1.0")
        docs.serve()                 # http://127.0.0.1:8000/docs
        # docs.serve(host="0.0.0.0", port=9000)

    In a process that runs a :class:`~korvo.router.Router`, the services
    connected to it are shown too, whatever process they run in. The page asks
    for them each time it is loaded::

        Router().start(TCPTransport("127.0.0.1", 6000))
        Docs(title="My API").serve()

    As in FastAPI, the docstrings of services and methods become their
    descriptions, rendered as Markdown; text after a form feed is left out.

    Args:
        title: Name shown in the page header and the browser tab.
        summary: Short text next to the title.
        description: Markdown shown above the services.
        version: Version of your API, shown next to the title.
    """

    def __init__(
        self,
        *,
        title: str = "Korvo",
        summary: str = "",
        description: str = "",
        version: str = "",
    ) -> None:
        self.title = title
        self.summary = summary
        self.description = description
        self.version = version
        self._host: str | None = None
        self._port: int | None = None
        self._url: str | None = None

    @property
    def url(self) -> str | None:
        """Swagger UI URL after :meth:`serve`, else ``None``."""
        return self._url

    def schema(self) -> dict[str, Any]:
        """RPC schema including methods and live endpoints."""
        return docs_schema(REGISTRY, RUNNING, self._info())

    def _info(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "summary": self.summary,
            "description": clean_docstring(self.description) or "",
            "version": self.version,
        }

    def serve(
        self,
        *,
        host: str = _DEFAULT_HOST,
        port: int = _DEFAULT_PORT,
    ) -> str:
        """Start the Docs HTTP server (UI, schema, Try-it) in a thread.

        Whoever can reach this address can call every started service, so
        think twice before binding it to anything but localhost.
        """
        if self._url is not None:
            return self._url

        url = serve_swagger(
            host=host,
            port=port,
            registry=REGISTRY,
            running=RUNNING,
            info=self._info(),
        )
        self._host = host
        self._port = port
        self._url = url
        return url

    def stop(self) -> None:
        """Stop the Docs HTTP server if running."""
        if self._host is not None and self._port is not None:
            stop_swagger(host=self._host, port=self._port)
        self._host = None
        self._port = None
        self._url = None
