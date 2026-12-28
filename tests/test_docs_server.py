from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timezone

import pytest
from daffi import TCPTransport

from korvo.docs import Docs
from korvo.documentation.server import _displayed, stop_swagger
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING
from korvo.service import Service


class Users(Service):
    service_name = "users"

    def get_user(self, user_id: int) -> int:
        return user_id


class Health(Service):
    service_name = "health"

    def ping(self) -> str:
        return "pong"


@pytest.fixture(autouse=True)
def clean():
    REGISTRY.clear()
    RUNNING.clear()
    yield
    stop_swagger(host="127.0.0.1", port=8765)
    REGISTRY.clear()
    RUNNING.clear()


def _get(url: str) -> tuple[int, bytes]:
    with urllib.request.urlopen(url, timeout=2) as resp:
        return resp.status, resp.read()


def test_docs_shows_each_service_section_with_endpoint():
    REGISTRY.register_service(Users())
    REGISTRY.register_service(Health())
    RUNNING.register(
        "users",
        mode="service",
        transport=TCPTransport("127.0.0.1", 5000),
        node=object(),
        app_name="users-node",
    )
    RUNNING.register(
        "health",
        mode="worker",
        transport=TCPTransport("127.0.0.1", 6000),
        node=object(),
        app_name="health-worker",
    )

    docs = Docs()
    try:
        url = docs.serve(host="127.0.0.1", port=8765)
        assert url.endswith("/docs")

        status, html = _get(url)
        assert status == 200
        assert b'fetch("/call"' in html
        assert b"<script src" not in html  # works offline, no Daffi JS client

        status, raw = _get("http://127.0.0.1:8765/schema.json")
        assert status == 200
        schema = json.loads(raw.decode("utf-8"))
        assert "users" in schema["services"]
        assert "health" in schema["services"]
        assert schema["services"]["users"]["endpoint"]["port"] == 5000
        assert schema["services"]["users"]["endpoint"]["mode"] == "service"
        assert schema["services"]["health"]["endpoint"]["mode"] == "worker"
        assert schema["services"]["health"]["endpoint"]["port"] == 6000
        assert "get_user" in schema["services"]["users"]["methods"]
        assert "ping" in schema["services"]["health"]["methods"]
    finally:
        docs.stop()


def test_displayed_turns_everything_into_json():
    aware = datetime(2026, 1, 1, tzinfo=timezone.utc)
    value = {
        1: [b"ok\xff", aware, (1, None)],
        b"key": 1,
        aware: 2,
        (1, b"x"): 3,
        None: 4,
        "same": {"a": True, "b": 1.5},
    }
    assert json.loads(json.dumps(_displayed(value))) == {
        "1": ["ok\\xff", "2026-01-01T00:00:00+00:00", [1, None]],
        "key": 1,
        "2026-01-01T00:00:00+00:00": 2,
        "[1, 'x']": 3,
        "null": 4,
        "same": {"a": True, "b": 1.5},
    }
