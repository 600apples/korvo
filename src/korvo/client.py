"""Korvo client with dynamic service/method proxies."""

from __future__ import annotations

from typing import Any

from daffi.transports import Transport

from korvo.protocol.envelope import decode_response, encode_request
from korvo.protocol.exceptions import remote_error_from_payload
from korvo.transports import daffi as daffi_transport


class MethodProxy:
    """Callable proxy for a single remote method."""

    def __init__(
        self,
        client: Client,
        service_name: str,
        method_name: str,
    ) -> None:
        self._client = client
        self._service_name = service_name
        self._method_name = method_name

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._client._call(
            self._service_name,
            self._method_name,
            args,
            kwargs,
        )


class ServiceProxy:
    """Dynamic attribute access for methods of a named remote service."""

    def __init__(self, client: Client, service_name: str) -> None:
        self._client = client
        self._service_name = service_name

    def __getattr__(self, method_name: str) -> MethodProxy:
        if method_name.startswith("_"):
            raise AttributeError(method_name)
        return MethodProxy(self._client, self._service_name, method_name)


class Client:
    """Korvo RPC client backed by sync Daffi."""

    def __init__(
        self,
        *,
        _daffi_client: Any,
        _conn: Any,
        timeout: float | None = 30.0,
    ) -> None:
        self._daffi_client = _daffi_client
        self._conn = _conn
        self.timeout = timeout

    @classmethod
    def connect(
        cls,
        transport: Transport,
        *,
        app_name: str | None = None,
        timeout: float | None = 30.0,
        **kwargs: Any,
    ) -> Client:
        """Connect to a Korvo service or router endpoint.

        ``transport`` is a :class:`~daffi.transports.TCPTransport` or
        :class:`~daffi.transports.UnixTransport`.
        """
        daffi_client, conn = daffi_transport.connect_caller(
            transport=transport,
            app_name=app_name,
            **kwargs,
        )
        return cls(_daffi_client=daffi_client, _conn=conn, timeout=timeout)

    def service(self, service_name: str) -> ServiceProxy:
        """Return a dynamic proxy for *service_name*."""
        if not service_name:
            raise ValueError("service_name must be a non-empty string")
        return ServiceProxy(self, service_name)

    def _call(
        self,
        service_name: str,
        method_name: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> Any:
        qualified = f"{service_name}.{method_name}"
        frame = encode_request(qualified, args, kwargs)
        response = daffi_transport.call_dispatch(
            self._conn,
            service_name,
            frame,
            timeout=self.timeout,
        )
        ok, body = decode_response(response)
        if ok:
            return body
        raise remote_error_from_payload(body)

    def close(self) -> None:
        """Stop the underlying Daffi client."""
        self._daffi_client.stop()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
