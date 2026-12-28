# Client

## Connect

```python
from korvo import Client, TCPTransport

with Client.connect(TCPTransport("127.0.0.1", 5000), timeout=5) as client:
    ...
```

- Omit `app_name` and Korvo assigns a unique name.
- Point at a stand-alone service address, or at a **router** when services sit behind one.

## Call a method

```python
from pydantic import BaseModel

from korvo import Client, TCPTransport


class CreateUser(BaseModel):
    name: str
    email: str


with Client.connect(TCPTransport("127.0.0.1", 5000)) as client:
    users = client.service("users")
    created = users.create_user(
        CreateUser(name="Ada", email="ada@example.com")
    )
    print(users.get_user(created["id"]))
```

Methods look like normal Python calls. Keyword-only and positional-only parameters are respected.

## Errors

Remote failures surface as Korvo exceptions, for example:

| Situation | Typical exception |
|-----------|-------------------|
| Unknown service / method | `RemoteMethodNotFoundError` |
| Bad arguments | `RemoteValidationError` |
| Exception inside the method | `RemoteExecutionError` |
| Value that cannot be sent | `SerializationError` / `RemoteSerializationError` |

```python
from korvo import RemoteMethodNotFoundError

try:
    client.service("missing").ping()
except RemoteMethodNotFoundError as exc:
    print(exc.code, exc)
```
