from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, Enum as SAEnum, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin
from app.models.enums import HandoffOrigin, HandoffReason, HandoffStatus

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.models.order_item import OrderItem
    from app.models.after_sales_case import AfterSalesCase
    from app.models.support_agent import SupportAgent
    from app.models.agent_run import AgentRun
    from app.models.confirmation_request import ConfirmationRequest
    from app.models.message import Message


class HandoffTicket(CreatedAtMixin, Base):
    __tablename__ = "handoff_tickets"
    __table_args__ = (CheckConstraint("length(trim(summary)) > 0", name="ck_handoff_tickets_summary_nonblank"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False, unique=True)
    status: Mapped[HandoffStatus] = mapped_column(
        SAEnum(HandoffStatus, name="handoff_status", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False)
    reason: Mapped[HandoffReason] = mapped_column(
        SAEnum(HandoffReason, name="handoff_reason", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    related_order_item_id: Mapped[int | None] = mapped_column(ForeignKey("order_items.id", ondelete="RESTRICT"), index=True)
    related_after_sales_case_id: Mapped[int | None] = mapped_column(ForeignKey("after_sales_cases.id", ondelete="RESTRICT"), index=True)
    support_agent_id: Mapped[int | None] = mapped_column(ForeignKey("support_agents.id", ondelete="RESTRICT"), index=True)
    resolution_summary: Mapped[str | None] = mapped_column(Text)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    origin: Mapped[HandoffOrigin] = mapped_column(
        SAEnum(HandoffOrigin, name="handoff_origin", native_enum=False,
               create_constraint=True, validate_strings=True),
        nullable=False, default=HandoffOrigin.OTHER, server_default=HandoffOrigin.OTHER.value,
    )
    source_agent_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="RESTRICT"), index=True,
    )
    source_agent_step_no: Mapped[int | None] = mapped_column(Integer)
    source_confirmation_id: Mapped[int | None] = mapped_column(
        ForeignKey("confirmation_requests.id", ondelete="RESTRICT"), index=True,
    )
    system_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="RESTRICT"),
    )

    conversation: Mapped[Conversation] = relationship(back_populates="handoff_ticket")
    related_order_item: Mapped[OrderItem | None] = relationship(foreign_keys=[related_order_item_id])
    related_after_sales_case: Mapped[AfterSalesCase | None] = relationship(foreign_keys=[related_after_sales_case_id])
    support_agent: Mapped[SupportAgent | None] = relationship(back_populates="handoff_tickets")
    source_agent_run: Mapped[AgentRun | None] = relationship(
        foreign_keys=[source_agent_run_id], back_populates="handoff_tickets",
    )
    source_confirmation: Mapped[ConfirmationRequest | None] = relationship(
        foreign_keys=[source_confirmation_id],
    )
    system_message: Mapped[Message | None] = relationship(foreign_keys=[system_message_id])
