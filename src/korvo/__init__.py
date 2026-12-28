"""Korvo — typed, distributed services from ordinary Python classes."""

from daffi import TCPTransport, UnixTransport

from korvo.__about__ import __version__
from korvo.client import Client
from korvo.docs import Docs
from korvo.documentation import build_rpc_schema
from korvo.group import ServiceGroup
from korvo.protocol.exceptions import (
    KorvoError,
    RemoteError,
    RemoteExecutionError,
    RemoteMethodNotFoundError,
    RemoteSerializationError,
    RemoteValidationError,
    SerializationError,
)
from korvo.router import Router
from korvo.service import Service

__all__ = [
    "Client",
    "Docs",
    "Router",
    "Service",
    "ServiceGroup",
    "TCPTransport",
    "UnixTransport",
    "build_rpc_schema",
    "KorvoError",
    "RemoteError",
    "RemoteExecutionError",
    "RemoteMethodNotFoundError",
    "RemoteSerializationError",
    "RemoteValidationError",
    "SerializationError",
    "__version__",
]
