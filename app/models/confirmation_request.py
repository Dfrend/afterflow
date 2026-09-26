from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, DateTime, Enum as SAEnum, ForeignKey, Index, Integer, JSON, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin
from app.models.enums import ConfirmationStatus

if TYPE_CHECKING:
    from app.models.conversation import Conversation


class ConfirmationRequest(CreatedAtMixin, Base):
    __tablename__ = "confirmation_requests"
    __table_args__ = (
        CheckConstraint("length(trim(tool_name)) > 0", name="ck_confirmations_tool_name_nonblank"),
        CheckConstraint("length(trim(summary)) > 0", name="ck_confirmations_summary_nonblank"),
        CheckConstraint(
            "(status = 'PENDING' AND resolved_at IS NULL) OR "
            "(status != 'PENDING' AND resolved_at IS NOT NULL)",
            name="ck_confirmations_resolution",
        ),
        Index(
            "uq_confirmations_conversation_pending", "conversation_id", unique=True,
            postgresql_where=text("status = 'PENDING'"),
            sqlite_where=text("status = 'PENDING'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[ConfirmationStatus] = mapped_column(
        SAEnum(ConfirmationStatus, name="confirmation_status", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    conversation: Mapped[Conversation] = relationship(back_populates="confirmation_requests")
