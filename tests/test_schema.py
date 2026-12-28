from pydantic import BaseModel

from korvo.documentation.schema import build_rpc_schema
from korvo.registry.registry import REGISTRY
from korvo.service import Service


class User(BaseModel):
    id: int
    name: str


class DemoService(Service):
    service_name = "demo"

    async def get_user(self, user_id: int) -> User:
        return User(id=user_id, name="x")


def test_build_rpc_schema(monkeypatch):
    REGISTRY.clear()
    REGISTRY.register_service(DemoService())
    schema = build_rpc_schema()
    assert "demo" in schema["services"]
    method = schema["services"]["demo"]["methods"]["get_user"]
    assert method["qualified_name"] == "demo.get_user"
    assert method["parameters"][0]["name"] == "user_id"
    assert method["returns"]["type"] == "User"
    REGISTRY.clear()
