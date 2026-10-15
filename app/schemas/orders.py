from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.models import OrderStatus, WarrantyProvider


class ProductSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    brand: str | None
    model: str | None
    category: str
    knowledge_key: str


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    quantity: int
    unit_price: Decimal
    store_key: str | None
    warranty_provider: WarrantyProvider | None
    warranty_months: int | None
    product: ProductSummary


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    status: OrderStatus
    total_amount: Decimal
    created_at: datetime
    paid_at: datetime | None
    shipped_at: datetime | None
    delivered_at: datetime | None
    items: list[OrderItemRead]
