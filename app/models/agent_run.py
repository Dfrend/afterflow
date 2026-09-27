from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import AgentRunStatus

if TYPE_CHECKING:
    from app.models.message import Message
    from app.models.agent_step import AgentStep
    from app.models.provider_attempt import ProviderAttempt
    from app.models.tool_observation import ToolObservation
    from app.models.guard_event import GuardEvent
    from app.models.confirmation_request import ConfirmationRequest
    from app.models.confirmation_execution import ConfirmationExecution
    from app.models.handoff_ticket import HandoffTicket


class AgentRun(Base):
    """Trace for one AgentRuntime.process_turn invocation."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("trigger_message_id", name="uq_agent_runs_trigger_message"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    trigger_message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    model: Mapped[str | None] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[AgentRunStatus] = mapped_column(
        SAEnum(AgentRunStatus, name="agent_run_status", native_enum=False,
               create_constraint=True, validate_strings=True),
        nullable=False, default=AgentRunStatus.RUNNING,
    )
    step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    final_error_code: Mapped[str | None] = mapped_column(String(100))
    failure_step_no: Mapped[int | None] = mapped_column(Integer)
    final_error_type: Mapped[str | None] = mapped_column(String(50))
    provider_attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    tool_validation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    tool_execution_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    tool_retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    guard_trigger_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    steps: Mapped[list[AgentStep]] = relationship(
        back_populates="run", order_by="AgentStep.step_no", passive_deletes=True,
    )
    trigger_message: Mapped[Message] = relationship(foreign_keys=[trigger_message_id])
    provider_attempts: Mapped[list[ProviderAttempt]] = relationship(
        back_populates="run", order_by="ProviderAttempt.step_no, ProviderAttempt.attempt_no",
        passive_deletes=True,
    )
    tool_observations: Mapped[list[ToolObservation]] = relationship(
        back_populates="run", order_by="ToolObservation.step_no", passive_deletes=True,
    )
    guard_events: Mapped[list[GuardEvent]] = relationship(
        back_populates="run", order_by="GuardEvent.id", passive_deletes=True,
    )
    confirmation_requests: Mapped[list[ConfirmationRequest]] = relationship(
        foreign_keys="ConfirmationRequest.source_agent_run_id",
        back_populates="source_agent_run", order_by="ConfirmationRequest.id",
        passive_deletes=True,
    )
    confirmation_executions: Mapped[list[ConfirmationExecution]] = relationship(
        foreign_keys="ConfirmationExecution.source_agent_run_id",
        back_populates="source_agent_run", order_by="ConfirmationExecution.id",
        passive_deletes=True,
    )
    handoff_tickets: Mapped[list[HandoffTicket]] = relationship(
        foreign_keys="HandoffTicket.source_agent_run_id",
        back_populates="source_agent_run", order_by="HandoffTicket.id",
        passive_deletes=True,
    )
