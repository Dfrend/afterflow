from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.models.after_sales_case import AfterSalesCase
    from app.models.order import Order


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    orders: Mapped[list[Order]] = relationship(
        back_populates="user",
        passive_deletes=True,
    )
    after_sales_cases: Mapped[list[AfterSalesCase]] = relationship(
        back_populates="user",
        passive_deletes=True,
    )
    conversations: Mapped[list[Conversation]] = relationship(back_populates="user", passive_deletes=True)
