"""Call the microservices through the router.

Usage (with 1-router.py and services 2 to 4 running):
    python examples/services_via_router/5-client.py
"""

from __future__ import annotations

import logging

from korvo import Client, TCPTransport

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("example.client")


def main() -> None:
    # One connection reaches every service, whatever process it runs in.
    with Client.connect(TCPTransport("127.0.0.1", 6000)) as client:
        logger.info("users: %s", client.service("users").list_users())
        logger.info("products: %s", client.service("products").search(text="key"))
        order = client.service("orders").create_order(
            {"user_id": 1, "product_id": 2, "quantity": 3}
        )
        logger.info("order: %s", order)


if __name__ == "__main__":
    main()
