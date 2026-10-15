from pydantic import BaseModel, ConfigDict


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    knowledge_key: str
    name: str
    brand: str | None
    model: str | None
    category: str
