from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ConfirmationExecutionStatus, ConfirmationStatus, ToolErrorClass

if TYPE_CHECKING:
    from app.models.agent_run import AgentRun
    from app.models.confirmation_request import ConfirmationRequest
    from app.models.message import Message
    from app.models.after_sales_case import AfterSalesCase
    from app.models.handoff_ticket import HandoffTicket


class ConfirmationExecution(Base):
    """Outcome of one dispatched WRITE Tool after explicit confirmation."""

    __tablename__ = "confirmation_executions"
    __table_args__ = (
        UniqueConstraint("confirmation_request_id", name="uq_confirmation_executions_request"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    confirmation_request_id: Mapped[int] = mapped_column(
        ForeignKey("confirmation_requests.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    source_agent_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="RESTRICT"), index=True,
    )
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[ConfirmationExecutionStatus] = mapped_column(
        SAEnum(ConfirmationExecutionStatus, name="confirmation_execution_status", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False,
    )
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_class: Mapped[ToolErrorClass | None] = mapped_column(
        SAEnum(ToolErrorClass, name="confirmation_execution_error_class", native_enum=False,
               create_constraint=True, validate_strings=True),
    )
    confirmation_status: Mapped[ConfirmationStatus] = mapped_column(
        SAEnum(ConfirmationStatus, name="confirmation_execution_confirmation_status", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False,
    )
    output_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="RESTRICT"),
    )
    after_sales_case_id: Mapped[int | None] = mapped_column(
        ForeignKey("after_sales_cases.id", ondelete="RESTRICT"), index=True,
    )
    handoff_ticket_id: Mapped[int | None] = mapped_column(
        ForeignKey("handoff_tickets.id", ondelete="RESTRICT"), index=True,
    )

    confirmation_request: Mapped[ConfirmationRequest] = relationship(back_populates="execution")
    source_agent_run: Mapped[AgentRun | None] = relationship(
        foreign_keys=[source_agent_run_id], back_populates="confirmation_executions",
    )
    output_message: Mapped[Message | None] = relationship(foreign_keys=[output_message_id])
    after_sales_case: Mapped[AfterSalesCase | None] = relationship(foreign_keys=[after_sales_case_id])
    handoff_ticket: Mapped[HandoffTicket | None] = relationship(foreign_keys=[handoff_ticket_id])
