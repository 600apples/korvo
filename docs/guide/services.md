# Services

A Korvo **service** is a subclass of `Service`. Public methods become RPC endpoints.

## Defining a service

```python
from korvo import Service

class Orders(Service):
    service_name = "orders"  # optional; defaults to the class name

    def total(self, user_id: int) -> float:
        return 19.99
```

Rules of thumb:

- Methods whose names start with `_` are private and never exposed.
- Lifecycle helpers (`start`, `stop`, `join`, …) and membership hooks are not RPC.
- `@classmethod`s are not registered as RPC methods.
- `def` and `async def` methods are both fine.

A service answers on the address it was started on, not on those of other services in the process.

`service_name` must be unique among the started services of **one process**. Several processes may use the same name behind a router (they take turns).

## Starting and stopping

```python
from korvo import TCPTransport

orders = Orders()
orders.start(TCPTransport("127.0.0.1", 5000))
# … later
orders.stop()
```

Or block until interrupted:

```python
orders.join()  # Ctrl+C / stop()
```

`__init__` may take any arguments.

## Callbacks and workers

Korvo automatically registers dispatch callbacks when a service starts. By
default, callbacks are processed sequentially (`workers=1`).

Set `workers` to a value greater than `1` to enable parallel processing of
callbacks using a thread pool:

```python
orders.start(TCPTransport("127.0.0.1", 5000), workers=4)
```

The same argument is supported by `connect_to_router`. Each service gets
workers of its own, also when several share an address, so a busy service never
holds up another.

## Service groups

```python
from korvo import ServiceGroup

group = ServiceGroup(Users(), Health())
group.start(TCPTransport("127.0.0.1", 5000))
group.join()
group.stop()
```

`start`, `connect_to_router`, `join`, and `stop` mirror a single service.

## Membership hooks

Optional hooks fire when a client connects or disconnects (not exposed as RPC):

```python
def on_client_connect(self, name: str) -> None:
    print("hello", name)

def on_client_disconnect(self, name: str) -> None:
    print("bye", name)
```

## Arguments and returns

Type hints drive validation. Pydantic models are a natural fit for structured inputs and outputs; results arrive as plain data on the client (for example a model as a `dict`).
