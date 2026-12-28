# Stand-alone services

Runnable copy: `examples/stand_alone_service/`.

Two services in one process (`users`, `health`), a Docs UI, and a separate client.

## Run

```bash
# terminal 1
python examples/stand_alone_service/1-users_service.py

# terminal 2
python examples/stand_alone_service/2-users_client.py
```

- Services: `127.0.0.1:5000`
- Docs: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

## What it shows

- `ServiceGroup` hosting more than one service on one transport
- Pydantic models for create/get user
- `Docs` next to the services
- A client using `Client.connect` and `client.service("users")`

Users in this example live **in memory** — a restarted service starts empty even if the client reconnects.
