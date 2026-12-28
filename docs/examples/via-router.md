# Services via router

Runnable copy: `examples/services_via_router/`.

A router with Docs, three workers (`users`, `products`, `orders`), and a client. `orders` may call the other services through the same router.

## Run (each in its own terminal)

```bash
python examples/services_via_router/1-router.py
python examples/services_via_router/2-users_service.py
python examples/services_via_router/3-products_service.py
python examples/services_via_router/4-orders_service.py
python examples/services_via_router/5-client.py
```

- Router: `127.0.0.1:6000`
- Docs: [http://127.0.0.1:8001/docs](http://127.0.0.1:8001/docs) — reload after workers start

## What it shows

- `Router` as the single entry point for clients
- Workers using `connect_to_router`
- Docs on the router process listing remote services
- One client reaching every service by name

```python
with Client.connect(TCPTransport("127.0.0.1", 6000)) as client:
    client.service("users").list_users()
    client.service("products").search(text="key")
    client.service("orders").create_order(
        {"user_id": 1, "product_id": 2, "quantity": 3}
    )
```
