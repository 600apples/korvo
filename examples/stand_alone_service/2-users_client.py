"""Call the example UserService.

Usage (with 1-users_service.py running):
    python examples/stand_alone_service/2-users_client.py
"""

from __future__ import annotations

import logging

from pydantic import BaseModel

from korvo import Client, TCPTransport

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("example.users_client")


class CreateUser(BaseModel):
    name: str
    email: str


def main() -> None:
    # Optional app_name=...; omit it and Daffi assigns a unique hostname-uuid.
    with Client.connect(TCPTransport("127.0.0.1", 5000), app_name="demo-client") as client:
        users = client.service("users")
        created = users.create_user(CreateUser(name="Ada", email="ada@example.com"))
        logger.info("created: %s", created)
        fetched = users.get_user(created["id"])



        import time
        time.sleep(100)
        fetched = users.get_user(created["id"])


        logger.info("fetched: %s", fetched)


if __name__ == "__main__":
    main()
