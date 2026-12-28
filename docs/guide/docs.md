# Docs UI

`Docs` serves a Swagger-style UI over the services known to its process.

Install the optional extra for Markdown rendering in the UI:

```bash
pip install korvo[docs]
```

```python
from korvo import Docs

docs = Docs(
    title="Users API",
    summary="Demo services",
    description="Optional **Markdown** blurb.",
    version="1.0",
)
url = docs.serve(port=8000)  # → http://127.0.0.1:8000/docs
```

## What it shows

- Every **local** started service (each as its own section).
- If this process runs a **router**, also every service connected to that router.
- Method signatures, descriptions from docstrings, and connection metadata (mode, host, TLS, …).

## Try-it

From the UI you can call methods with JSON. The Docs server opens a short-lived client to the real service over that service’s own transport (TCP, Unix, …), so you can try services a browser cannot reach directly.

## Where to run it

| Process                      | Effect                                               |
|------------------------------|------------------------------------------------------|
| Next to stand-alone services | Lists those services.                                |
| Next to a router             | Lists services as they connect (reload after start). |

```python
# Typical: Docs beside the router
router.start(TCPTransport("127.0.0.1", 6000))
Docs(title="Shop API").serve(port=8001)
router.join()
```
