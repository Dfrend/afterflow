from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.handoff_ticket import HandoffTicket


class SupportAgent(Base):
    __tablename__ = "support_agents"
    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="ck_support_agents_name_nonblank"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    handoff_tickets: Mapped[list[HandoffTicket]] = relationship(back_populates="support_agent")
