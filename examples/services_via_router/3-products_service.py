"""Products microservice. Start 1-router.py first.

Usage:
    python examples/services_via_router/3-products_service.py
"""

from __future__ import annotations

import logging

from pydantic import BaseModel

from korvo import Service, TCPTransport

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("example.products")


class Product(BaseModel):
    id: int
    title: str
    price: float


class ProductService(Service):
    """Catalogue of the shop."""

    service_name = "products"

    def __init__(self) -> None:
        self._products = {
            1: Product(id=1, title="Keyboard", price=49.5),
            2: Product(id=2, title="Mouse", price=19.0),
        }

    def get_product(self, product_id: int) -> Product:
        """Return one product by id."""
        if product_id not in self._products:
            raise LookupError(f"No product with id {product_id}")
        return self._products[product_id]

    async def search(self, text: str = "") -> list[Product]:
        """Find products whose title contains `text`."""
        return [p for p in self._products.values() if text.lower() in p.title.lower()]


def main() -> None:
    products = ProductService()
    products.connect_to_router(TCPTransport("127.0.0.1", 6000))
    logger.info("products connected to the router")
    products.join()


if __name__ == "__main__":
    main()
