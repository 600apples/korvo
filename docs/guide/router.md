# Router

Use a **router** when services live in separate processes (or you want replicas).

```text
Client ──► Router ──► Users service
                  └──► Orders service
                  └──► Users replica (optional)
```

## Start a router

```python
from korvo import Docs, Router, TCPTransport

router = Router()
router.start(TCPTransport("127.0.0.1", 6000))

# Docs here see every service that connects to this router.
Docs(title="Shop API").serve(port=8001)

router.join()
```

## Connect a service

In another process:

```python
from korvo import Service, TCPTransport

class Users(Service):
    service_name = "users"

    def list_users(self) -> list[str]:
        return ["Ada"]

users = Users()
users.connect_to_router(TCPTransport("127.0.0.1", 6000))
users.join()
```

## Client

Clients connect to the **router** address, not to each service:

```python
from korvo import Client, TCPTransport

with Client.connect(TCPTransport("127.0.0.1", 6000)) as client:
    print(client.service("users").list_users())
```

The router sends each call to a process that offers that service. If several services use the same `service_name`, they share the load (round-robin).

