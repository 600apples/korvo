# Transports & TLS

Korvo services and clients communicate over TCP or Unix domain sockets. TLS is available on TCP when you need encryption.

## TCP

```python
from korvo import TCPTransport

TCPTransport("127.0.0.1", 5000)
```

## Unix domain sockets

```python
from korvo import UnixTransport

UnixTransport("/tmp/korvo.sock")
```

Useful on one machine when you do not want a TCP port.

## TLS

Pass certificate paths when creating the transport:

```python
TCPTransport(
    "127.0.0.1",
    5443,
    tls=True,
    cert="server.pem",
    key="server.key",
    ca="ca.pem",  # when clients must verify the server / mutual TLS
)
```

Clients use a matching TLS-enabled transport to connect. Keep certs and keys out of the repo; generate them for local tests (see the project’s TLS tests for a self-signed helper).

## Shared address

Several services started on the **same** address in one process share that endpoint.
