from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Enum as SAEnum, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin
from app.models.enums import MessageSenderType

if TYPE_CHECKING:
    from app.models.conversation import Conversation


class Message(CreatedAtMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence_no", name="uq_messages_conversation_sequence"),
        CheckConstraint("length(trim(content)) > 0", name="ck_messages_content_nonblank"),
        CheckConstraint("sequence_no > 0", name="ck_messages_sequence_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False, index=True)
    sender_type: Mapped[MessageSenderType] = mapped_column(
        SAEnum(MessageSenderType, name="message_sender_type", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
