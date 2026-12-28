# Getting Started

## Install

```bash
pip install korvo
```

Python 3.10 or newer.

---

## Minimal service and client

**`service.py`**

```python
from pydantic import BaseModel

from korvo import Docs, Service, TCPTransport


class User(BaseModel):
    id: int
    name: str


class CreateUser(BaseModel):
    name: str
    email: str


class Users(Service):
    """Create and look up users."""

    service_name = "users"

    def __init__(self) -> None:
        self._users: dict[int, User] = {}
        self._next_id = 1

    def get_user(self, user_id: int) -> User:
        return self._users[user_id]

    def create_user(self, data: CreateUser) -> User:
        user = User(id=self._next_id, name=data.name)
        self._users[user.id] = user
        self._next_id += 1
        return user


users = Users()
users.start(TCPTransport("127.0.0.1", 5000))

Docs(title="Users API").serve(port=8000)  # http://127.0.0.1:8000/docs
users.join()
```

**`client.py`**

```python
from pydantic import BaseModel

from korvo import Client, TCPTransport


class CreateUser(BaseModel):
    name: str
    email: str


with Client.connect(TCPTransport("127.0.0.1", 5000)) as client:
    users = client.service("users")
    created = users.create_user(CreateUser(name="Ada", email="ada@example.com"))
    print(created)  # {'id': 1, 'name': 'Ada'}
    print(users.get_user(created["id"]))
```

Start the service first, then the client:

```bash
python service.py
python client.py
```

Open the Docs UI at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) to try methods from the browser.

---

## Several services in one process

```python
from korvo import Docs, Service, ServiceGroup, TCPTransport

class Health(Service):
    service_name = "health"

    def ping(self) -> str:
        return "pong"

group = ServiceGroup(Users(), Health())
group.start(TCPTransport("127.0.0.1", 5000))
Docs(title="API").serve(port=8000)
group.join()
```

They share one connection endpoint. The client picks a service by name: `client.service("users")`, `client.service("health")`.
