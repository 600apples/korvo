"""Run two Korvo services on one address + central Docs UI.

Usage:
    python examples/stand_alone_service/1-users_service.py
"""

from __future__ import annotations

import logging

from pydantic import BaseModel

from korvo import Docs, Service, ServiceGroup, TCPTransport

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("example.users_service")


class User(BaseModel):
    id: int
    name: str


class CreateUser(BaseModel):
    name: str
    email: str


class UserService(Service):
    """Create and look up users.

    Users live **in memory**, so they are gone after a restart.
    """

    service_name = "users"

    def __init__(self) -> None:
        self._users: dict[int, User] = {}
        self._next_id = 1

    def get_user(self, user_id: int) -> User:
        """Return one user by id.

        Fails with `EXECUTION_ERROR` when there is no such user.
        """
        if user_id not in self._users:
            raise LookupError(f"No user with id {user_id}")
        return self._users[user_id]

    async def create_user(self, data: CreateUser) -> User:
        """Create a user.

        - **name**: display name
        - **email**: contact address, not stored in this example
        """
        user = User(id=self._next_id, name=data.name)
        self._users[user.id] = user
        self._next_id += 1
        return user

    def on_client_connect(self, name: str) -> None:
        logger.info("users: client connected: %s", name)

    def on_client_disconnect(self, name: str) -> None:
        logger.info("users: client disconnected: %s", name)


class HealthService(Service):
    """Liveness checks."""

    service_name = "health"

    def ping(self) -> str:
        """Answer `pong` while the service is up."""
        return "pong"


def main() -> None:
    services = ServiceGroup(UserService(), HealthService())
    services.start(TCPTransport(host="127.0.0.1", port=5000))

    # Serves the UI and forwards its Try-it calls to every service.
    docs = Docs(
        title="Users API",
        summary="Korvo example",
        version="1.0",
    )
    url = docs.serve(port=8000)
    logger.info("users and health on 127.0.0.1:5000")
    logger.info("Docs UI: %s", url)

    services.join()


if __name__ == "__main__":
    main()
