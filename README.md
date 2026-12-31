# Korvo

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Docs](https://img.shields.io/badge/docs-gh--pages-red)](https://600apples.github.io/korvo/)
[![PyPI](https://img.shields.io/pypi/v/korvo.svg)](https://pypi.org/project/korvo/)


**Blazingly fast, typed RPC framework for Python.**

Korvo is a high-performance Python framework for building typed, distributed services from ordinary Python classes.

Define your business logic with familiar Python methods, type annotations, and Pydantic models. Korvo handles remote execution, service discovery, validation, and automatic documentation — without separate API definitions or manually maintained schemas.

Built for speed and minimal overhead, Korvo delivers exceptional performance compared to conventional Python RPC solutions.

📖 **Full documentation: [https://600apples.github.io/korvo/](https://600apples.github.io/korvo/)**

## Why Korvo?

- **Blazing-fast RPC** — High-throughput communication with minimal latency and overhead.
- **Class-based services** — Turn ordinary Python classes into remotely callable services.
- **Fully typed interfaces** — Use Python type hints and Pydantic models for structured, validated data.
- **Automatic documentation** — Generate a unified, Swagger-style interface directly from your services.
- **Interactive playground** — Discover, inspect, and execute remote methods directly from your browser.
- **Sync and async support** — Write services using regular functions or `async def`.
- **Flexible deployment** — Run multiple services in one process or distribute them across processes.
- **Service composition** — Combine and manage multiple services through a single interface.

## Installation

```bash
pip install korvo
```

Requires Python 3.10+.

## Quick start

Create a service by extending `Service` and defining its public methods.

```python
from pydantic import BaseModel

from korvo import Client, Docs, Service, ServiceGroup, TCPTransport


class User(BaseModel):
    id: int
    name: str


class CreateUser(BaseModel):
    name: str
    email: str


class UserService(Service):
    """Manage users."""

    service_name = "users"

    def __init__(self) -> None:
        self._users: dict[int, User] = {}
        self._next_id = 1

    def get_user(self, user_id: int) -> User:
        return self._users[user_id]

    async def create_user(self, data: CreateUser) -> User:
        """Create a new user."""
        user = User(id=self._next_id, name=data.name)
        self._users[user.id] = user
        self._next_id += 1
        return user


class HealthService(Service):
    
    service_name = "health"

    def ping(self) -> str:
        return "pong"


# Compose services into one application.
services = ServiceGroup(UserService(), HealthService())
services.start(TCPTransport("127.0.0.1", 5000))

# Interactive documentation for every started service.
docs = Docs(
    title="My Application",
    summary="Application services",
    version="1.0.0",
)
docs.serve(port=8000)

services.join()
```

Open the documentation interface:

```text
http://127.0.0.1:8000/docs
```

Your services, methods, descriptions, parameters, and data models are presented in one place.

### Callbacks and workers

Korvo automatically registers dispatch callbacks when a service starts. By default, callbacks are processed sequentially (`workers=1`).

Set `workers` to a value greater than `1` to enable parallel processing of callbacks using a thread pool:

```python
services.start(TCPTransport("127.0.0.1", 5000), workers=4)
```

The same argument is supported by `connect_to_router`. Each service gets workers of its own, also when several share an address, so a busy service never holds up another.

In another process, call them like local methods:

```python
from pydantic import BaseModel

from korvo import Client, TCPTransport


class CreateUser(BaseModel):
    name: str
    email: str


with Client.connect(TCPTransport("127.0.0.1", 5000)) as client:
    created = client.service("users").create_user(
        CreateUser(name="Ada", email="ada@example.com")
    )
    print(client.service("users").get_user(created["id"]))
```

## Models as service contracts

Korvo works naturally with structured Python data. 
Pydantic models make it easy to define the shape of your service interfaces without separate schemas or duplicate definitions.

```python
from typing import Optional

from pydantic import BaseModel, Field

from korvo import Service


class ProductInput(BaseModel):
    name: str = Field(min_length=2)
    price: float = Field(gt=0)
    description: Optional[str] = None


class Product(BaseModel):
    id: int
    name: str
    price: float


class ProductService(Service):
    service_name = "products"

    def create(self, data: ProductInput) -> Product:
        ...
```

Python types and Pydantic models work together to describe your methods and their data.
Models are an integration that makes Korvo especially useful for structured contracts — not a requirement for every parameter.

## Services across processes

Services do not have to live in the same process. Korvo supports distributed layouts where services run independently and communicate through a shared service network.

```text
                 Application
                      |
                 Service Router
                      |
          +-----------+-----------+
          |           |           |
       Users       Products     Billing
       Service      Service      Service
          |           |           |
          +-----------+-----------+
                      |
                   Client
```

Each service can be developed, deployed, and maintained independently while remaining accessible through the same client interface:

```python
with Client.connect(TCPTransport("127.0.0.1", 6000)) as client:
    user = client.service("users").get_user(1)
```

## Interactive documentation

Korvo includes a built-in documentation interface that brings your services together.

Instead of manually writing and maintaining API documentation, Korvo discovers your service interfaces and presents them automatically:

- A unified view of available services
- Method signatures and parameter information
- Descriptions generated from Python docstrings
- Structured request and response data
- An interactive playground for executing service methods

Customize the page with a title, summary, description, and version — similar in spirit to how you brand an application API.

Keep business logic inside services, shared data structures inside models, and application composition in one place.

## Examples

See `examples/` for working samples:

- Multiple services in a single process (`examples/stand_alone_service`)
- Distributed services behind a router (`examples/services_via_router`)

## Development

```bash
git clone https://github.com/600apples/korvo.git
cd korvo
pip install -e ".[tests,docs,site]"
pytest
```
