# Korvo

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![PyPI](https://img.shields.io/pypi/v/korvo.svg)](https://pypi.org/project/korvo/)

**Blazingly fast, typed RPC framework for Python.**

Korvo is a high-performance Python framework for building typed, distributed services from ordinary Python classes.

Define your business logic with familiar Python methods, type annotations, and Pydantic models. Korvo handles remote execution, service discovery, validation, and automatic documentation — without separate API definitions or manually maintained schemas.

Built for speed and minimal overhead, Korvo delivers exceptional performance compared to conventional Python RPC solutions.

---

## Why Korvo?

- **Blazing-fast RPC** — High-throughput communication with minimal latency and overhead.
- **Class-based services** — Turn ordinary Python classes into remotely callable services.
- **Fully typed interfaces** — Use Python type hints and Pydantic models for structured, validated data.
- **Automatic documentation** — Generate a unified, Swagger-style interface directly from your services.
- **Interactive playground** — Discover, inspect, and execute remote methods directly from your browser.
- **Sync and async support** — Write services using regular functions or `async def`.
- **Flexible deployment** — Run multiple services in one process or distribute them across processes.
- **Service composition** — Combine and manage multiple services through a single interface.

---

## Installation

```bash
pip install korvo
```

Requires Python 3.10+.

---

## Two layouts

| Layout | When to use |
|--------|-------------|
| **Stand-alone** | One or more services in a process; clients connect to that address. |
| **Via router** | Each service in its own process; clients talk to the router. |

```text
Stand-alone                                 Via router
───────────                         ──────────
Client ──► Service(s)                 Client ──► Router ──► Service(s)
```

---

## Quick taste

```python
from korvo import Client, Service, TCPTransport


class Health(Service):
    service_name = "health"

    def ping(self) -> str:
        return "pong"


health = Health()
health.start(TCPTransport("127.0.0.1", 5000))

# elsewhere
with Client.connect(TCPTransport("127.0.0.1", 5000)) as client:
    assert client.service("health").ping() == "pong"
```
