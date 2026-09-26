from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Index, Integer, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.models.enums import ConversationStatus

if TYPE_CHECKING:
    from app.models.confirmation_request import ConfirmationRequest
    from app.models.handoff_ticket import HandoffTicket
    from app.models.message import Message
    from app.models.user import User


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        Index(
            "uq_conversations_user_active", "user_id", unique=True,
            postgresql_where=text("status != 'CLOSED'"),
            sqlite_where=text("status != 'CLOSED'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    status: Mapped[ConversationStatus] = mapped_column(
        SAEnum(ConversationStatus, name="conversation_status", native_enum=False,
               create_constraint=True, validate_strings=True),
        nullable=False,
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="conversations")
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation",
        order_by="Message.sequence_no",
        passive_deletes=True,
    )
    handoff_ticket: Mapped[HandoffTicket | None] = relationship(back_populates="conversation", uselist=False, passive_deletes=True)
    confirmation_requests: Mapped[list[ConfirmationRequest]] = relationship(back_populates="conversation", passive_deletes=True)
