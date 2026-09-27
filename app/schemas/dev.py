from pydantic import BaseModel, ConfigDict


class DevIdentityRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class DevIdentitiesRead(BaseModel):
    users: list[DevIdentityRead]
    support_agents: list[DevIdentityRead]
