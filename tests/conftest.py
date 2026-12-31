"""Pytest fixtures shared across Korvo tests."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Iterator
from typing import Any

import pytest
from daffi import _service as daffi_nodes

from helpers import free_port, make_self_signed_cert
from korvo import Docs
from korvo.registry.registry import REGISTRY
from korvo.runtime import RUNNING

OPENSSL = shutil.which("openssl")


@pytest.fixture
def clean_runtime() -> Iterator[None]:
    """Clear process-wide registry / running / shared nodes around a test."""
    REGISTRY.clear()
    RUNNING.clear()
    yield
    REGISTRY.clear()
    RUNNING.clear()
    assert daffi_nodes._nodes == []


@pytest.fixture
def started() -> Iterator[list[Any]]:
    """Collect startable nodes and stop them last-started-first."""
    nodes: list[Any] = []
    yield nodes
    for node in reversed(nodes):
        stop = getattr(node, "stop", None)
        if callable(stop):
            stop()


@pytest.fixture
def docs_port(started: list[Any]) -> int:
    docs = Docs()
    port = free_port()
    docs.serve(port=port)
    started.append(docs)
    return port


@pytest.fixture(scope="module")
def tls_certs(tmp_path_factory):
    """Self-signed certs for TLS tests: ``good``, ``other``, ``wrong_host``."""
    if OPENSSL is None:
        pytest.skip("openssl CLI is not available")
    directory = tmp_path_factory.mktemp("tls")
    try:
        return {
            "good": make_self_signed_cert(directory, "good"),
            "other": make_self_signed_cert(directory, "other"),
            "wrong_host": make_self_signed_cert(
                directory, "wronghost", san="DNS:not-this-host.example"
            ),
        }
    except (subprocess.CalledProcessError, RuntimeError) as exc:
        detail = getattr(exc, "stderr", b"") or str(exc)
        if isinstance(detail, bytes):
            detail = detail[:200]
        pytest.skip(f"cannot generate test certificates: {detail!r}")
