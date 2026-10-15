from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Enum as SAEnum, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import WarrantyProvider

if TYPE_CHECKING:
    from app.models.after_sales_case import AfterSalesCase
    from app.models.order import Order
    from app.models.product import Product


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_quantity_positive"),
        CheckConstraint(
            "unit_price >= 0",
            name="ck_order_items_unit_price_non_negative",
        ),
        CheckConstraint(
            "warranty_months IS NULL OR warranty_months >= 0",
            name="ck_order_items_warranty_months_non_negative",
        ),
        CheckConstraint(
            "warranty_provider IS NULL OR warranty_provider IN ('BRAND', 'STORE', 'NONE')",
            name="ck_order_items_warranty_provider",
        ),
        CheckConstraint(
            "store_key IS NULL OR length(trim(store_key)) > 0",
            name="ck_order_items_store_key_non_blank",
        ),
        CheckConstraint(
            "(warranty_provider = 'STORE' AND store_key IS NOT NULL) OR "
            "(warranty_provider IS NULL OR warranty_provider <> 'STORE')",
            name="ck_order_items_store_warranty_requires_store_key",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    store_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    warranty_provider: Mapped[WarrantyProvider | None] = mapped_column(
        SAEnum(
            WarrantyProvider,
            name="warranty_provider",
            native_enum=False,
            create_constraint=False,
            validate_strings=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        nullable=True,
    )
    warranty_months: Mapped[int | None] = mapped_column(Integer, nullable=True)

    order: Mapped[Order] = relationship(back_populates="items")
    product: Mapped[Product] = relationship(back_populates="order_items")
    after_sales_cases: Mapped[list[AfterSalesCase]] = relationship(
        back_populates="order_item",
        passive_deletes=True,
    )
