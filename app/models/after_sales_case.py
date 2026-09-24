from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import AfterSalesStatus, AfterSalesType, WarrantyResolution

if TYPE_CHECKING:
    from app.models.order_item import OrderItem
    from app.models.user import User


class AfterSalesCase(TimestampMixin, Base):
    __tablename__ = "after_sales_cases"
    __table_args__ = (
        CheckConstraint(
            "refund_amount >= 0",
            name="ck_after_sales_cases_refund_amount_non_negative",
        ),
        Index(
            "uq_after_sales_cases_order_item_effective",
            "order_item_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'PROCESSING', 'COMPLETED')"),
            sqlite_where=text("status IN ('PENDING', 'PROCESSING', 'COMPLETED')"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    order_item_id: Mapped[int] = mapped_column(
        ForeignKey("order_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    type: Mapped[AfterSalesType] = mapped_column(
        SAEnum(
            AfterSalesType,
            name="after_sales_type",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            length=32,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        nullable=False,
    )
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[AfterSalesStatus] = mapped_column(
        SAEnum(
            AfterSalesStatus,
            name="after_sales_status",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        nullable=False,
    )
    refund_amount: Mapped[float | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )
    warranty_resolution: Mapped[WarrantyResolution | None] = mapped_column(
        SAEnum(
            WarrantyResolution,
            name="warranty_resolution",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
            values_callable=lambda enum_type: [item.value for item in enum_type],
        ),
        nullable=True,
    )

    user: Mapped[User] = relationship(back_populates="after_sales_cases")
    order_item: Mapped[OrderItem] = relationship(
        back_populates="after_sales_cases",
    )


# Readable aliases for callers that prefer the model-specific enum names.
AfterSalesCaseType = AfterSalesType
AfterSalesCaseStatus = AfterSalesStatus
