"""Router for the example microservices, with the Docs UI for all of them.

Usage, each in its own terminal, in this order:
    python examples/services_via_router/1-router.py
    python examples/services_via_router/2-users_service.py
    python examples/services_via_router/3-products_service.py
    python examples/services_via_router/4-orders_service.py
    python examples/services_via_router/5-client.py

Docs UI: http://127.0.0.1:8001/docs (reload it after starting a service)
"""

from __future__ import annotations

import logging

from korvo import Docs, Router, TCPTransport

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("example.router")


def main() -> None:
    router = Router()
    router.start(TCPTransport("127.0.0.1", 6000))
    logger.info("router on 127.0.0.1:6000")

    docs = Docs(title="Shop API", summary="Services behind a router", version="1.0")
    logger.info("Docs UI: %s", docs.serve(port=8001))

    router.join()


if __name__ == "__main__":
    main()
