from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import CheckConstraint, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.order_item import OrderItem


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("price >= 0", name="ck_products_price_non_negative"),
        CheckConstraint(
            "length(trim(knowledge_key)) > 0",
            name="ck_products_knowledge_key_non_blank",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    knowledge_key: Mapped[str] = mapped_column(
        String(128), nullable=False, unique=True, index=True,
        default=lambda: f"product_{uuid4().hex}",
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    brand: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)

    order_items: Mapped[list[OrderItem]] = relationship(
        back_populates="product",
        passive_deletes=True,
    )
