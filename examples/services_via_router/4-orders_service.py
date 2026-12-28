"""Orders microservice, which calls the users and products microservices.

Start 1-router.py first.

Usage:
    python examples/services_via_router/4-orders_service.py
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, PositiveInt

from korvo import Client, Service, TCPTransport

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("example.orders")


class CreateOrder(BaseModel):
    user_id: int
    product_id: int
    quantity: PositiveInt


class Order(BaseModel):
    id: int
    customer: str
    product: str
    total: float


class OrderService(Service):
    """Place orders.

    Asks `users` and `products` through the same router.
    """

    service_name = "orders"

    def __init__(self, client: Client) -> None:
        self._users = client.service("users")
        self._products = client.service("products")
        self._next_id = 1

    def create_order(self, data: CreateOrder) -> Order:
        """Place an order.

        Fails if there is no such user or product, or if one of the other
        services is not running.
        """
        user = self._users.get_user(data.user_id)
        product = self._products.get_product(data.product_id)
        order = Order(
            id=self._next_id,
            customer=user["name"],
            product=product["title"],
            total=product["price"] * data.quantity,
        )
        self._next_id += 1
        return order


def main() -> None:
    router = TCPTransport("127.0.0.1", 6000)
    with Client.connect(router) as client:
        orders = OrderService(client)
        orders.connect_to_router(router)
        logger.info("orders connected to the router")
        orders.join()


if __name__ == "__main__":
    main()
