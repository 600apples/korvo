"""Docs header arguments and docstrings, as the page receives them."""

from __future__ import annotations

import json
import re
import socket
import urllib.request

import pytest

from korvo import Docs, Service, TCPTransport, build_rpc_schema
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING


class Documented(Service):
    """Manage **things**.

    Second paragraph.
    """

    service_name = "documented"

    def create(self, name: str) -> str:
        """Create a thing.

        - **name**: how to call it

        <script>alert(1)</script>
        \f
        Internal note.
        """
        return name

    def plain(self) -> None:
        pass


class Undocumented(Service):
    service_name = "undocumented"

    def ping(self) -> None:
        pass


@pytest.fixture(autouse=True)
def clean():
    REGISTRY.clear()
    RUNNING.clear()
    yield
    REGISTRY.clear()
    RUNNING.clear()


@pytest.fixture
def fetch():
    """Serve a ``Docs`` and return its page and schema."""
    served = []

    def run(docs):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = docs.serve(port=port)
        served.append(docs)
        with urllib.request.urlopen(url, timeout=2) as resp:
            page = resp.read().decode()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/schema.json", timeout=2) as resp:
            return page, json.load(resp)

    yield run
    for docs in served:
        docs.stop()


def test_docstrings_in_schema():
    REGISTRY.register_service(Documented())
    REGISTRY.register_service(Undocumented())
    services = build_rpc_schema()["services"]

    service = services["documented"]
    assert service["summary"] == "Manage things."
    assert service["description"] == "Manage **things**.\n\nSecond paragraph."

    create = service["methods"]["create"]
    assert create["summary"] == "Create a thing."
    assert "- **name**: how to call it" in create["description"]
    assert "Internal note" not in create["description"]

    assert service["methods"]["plain"]["description"] is None
    # Not the docstring of the ``Service`` base class.
    assert services["undocumented"]["description"] is None


def test_running_service_missing_from_the_registry():
    RUNNING.register(
        "ghost", mode="service", transport=TCPTransport("127.0.0.1", 1), node=None
    )
    schema = build_rpc_schema(running=RUNNING)
    assert schema["services"]["ghost"]["description"] is None


def test_docstrings_are_rendered_as_markdown(fetch):
    REGISTRY.register_service(Documented())
    _, schema = fetch(Docs())
    service = schema["services"]["documented"]
    assert "<strong>things</strong>" in service["description_html"]
    html = service["methods"]["create"]["description_html"]
    assert "<li><strong>name</strong>: how to call it</li>" in html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert service["methods"]["plain"]["description_html"] == ""


def test_header_from_arguments(fetch):
    page, schema = fetch(
        Docs(
            title="Shop <API>",
            summary="Orders & stock",
            version="2.1",
            description="""
            Read the [guide](https://example.com).

            Uses {{title}} literally.
            """,
        )
    )
    assert "<title>Shop &lt;API&gt;</title>" in page
    assert "<h1>Shop &lt;API&gt;</h1>" in page
    assert "<span>Orders &amp; stock</span>" in page
    assert '<span class="version">2.1</span>' in page
    assert '<a href="https://example.com">guide</a>' in page
    assert "Uses {{title}} literally." in page
    assert schema["info"]["title"] == "Shop <API>"
    assert schema["info"]["version"] == "2.1"


def test_default_header_has_no_extra_text(fetch):
    page, _ = fetch(Docs())
    assert "<h1>Korvo</h1>" in page
    assert 'class="info' not in page
    assert 'class="version"' not in page
    assert not re.search(r"\{\{\w+\}\}", page)
    assert "WebSocket" not in page
