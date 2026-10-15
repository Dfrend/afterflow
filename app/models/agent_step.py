from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import AgentStepStatus, AgentStepType

if TYPE_CHECKING:
    from app.models.agent_run import AgentRun
    from app.models.confirmation_request import ConfirmationRequest
    from app.models.handoff_ticket import HandoffTicket


class AgentStep(Base):
    """One logical provider decision round within an AgentRun."""

    __tablename__ = "agent_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "step_no", name="uq_agent_steps_run_step_no"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    step_no: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[AgentStepStatus] = mapped_column(
        SAEnum(AgentStepStatus, name="agent_step_status", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False,
    )
    response_type: Mapped[AgentStepType] = mapped_column(
        SAEnum(AgentStepType, name="agent_step_type", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False,
    )
    failure_reason: Mapped[str | None] = mapped_column(String(100))
    evaluation_facts: Mapped[dict[str, object] | None] = mapped_column(JSON)
    output_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="RESTRICT"),
    )
    confirmation_request_id: Mapped[int | None] = mapped_column(
        ForeignKey("confirmation_requests.id", ondelete="RESTRICT"),
    )
    handoff_ticket_id: Mapped[int | None] = mapped_column(
        ForeignKey("handoff_tickets.id", ondelete="RESTRICT"),
    )

    run: Mapped[AgentRun] = relationship(back_populates="steps")
    confirmation_request: Mapped[ConfirmationRequest | None] = relationship(
        foreign_keys=[confirmation_request_id],
    )
    handoff_ticket: Mapped[HandoffTicket | None] = relationship(
        foreign_keys=[handoff_ticket_id],
    )
