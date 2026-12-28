"""Users microservice. Start 1-router.py first.

Usage:
    python examples/services_via_router/2-users_service.py
"""

from __future__ import annotations

import logging

from pydantic import BaseModel

from korvo import Service, TCPTransport

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("example.users")


class User(BaseModel):
    id: int
    name: str


class UserService(Service):
    """Look up the customers of the shop."""

    service_name = "users"

    def __init__(self) -> None:
        self._users = {1: User(id=1, name="Ada"), 2: User(id=2, name="Linus")}

    def get_user(self, user_id: int) -> User:
        """Return one user by id."""
        if user_id not in self._users:
            raise LookupError(f"No user with id {user_id}")
        return self._users[user_id]

    def list_users(self) -> list[User]:
        """Return every user."""
        return list(self._users.values())


def main() -> None:
    users = UserService()
    users.connect_to_router(TCPTransport("127.0.0.1", 6000))
    logger.info("users connected to the router")
    users.join()


if __name__ == "__main__":
    main()
