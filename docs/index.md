# Korvo

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![PyPI](https://img.shields.io/pypi/v/korvo.svg)](https://pypi.org/project/korvo/)

**Korvo** is a Python framework for building typed, distributed services from ordinary Python classes.

Define your business logic as methods, describe your data with Python types and Pydantic models, and let Korvo turn them into discoverable, remotely callable services.

No separate API definitions. No manually maintained schemas. Just Python code, structured models, and an interactive interface for exploring and testing your services.

---

## Why Korvo?

- **Class-based services** — Organize your application into independent services using familiar Python classes.
- **Typed interfaces** — Use function signatures and type annotations to describe what your methods accept and return.
- **Model-driven development** — Use Pydantic models for structured inputs and outputs, including validation and custom model behavior.
- **Automatic documentation** — Generate a unified, Swagger-style interface directly from your services.
- **Interactive playground** — Explore available methods, inspect their parameters, and execute calls from the browser.
- **Async and sync support** — Write methods as regular functions or `async def`.
- **Flexible deployment** — Run multiple services in one process or distribute them across separate processes.
- **Service composition** — Group and manage several services through a single interface.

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

Korvo registers dispatch callbacks when a service starts. Use `workers` greater
than `1` for parallel callback processing
(see [Services](guide/services.md#callbacks-and-workers)).

