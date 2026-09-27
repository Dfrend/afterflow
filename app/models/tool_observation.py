from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Enum as SAEnum, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ToolErrorClass, ToolExecutionStatus, ToolValidationStatus

if TYPE_CHECKING:
    from app.models.agent_run import AgentRun
    from app.models.confirmation_request import ConfirmationRequest


class ToolObservation(Base):
    """Validation and execution outcome for one model-proposed Tool call."""

    __tablename__ = "tool_observations"
    __table_args__ = (
        UniqueConstraint("run_id", "step_no", name="uq_tool_observations_run_step"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    step_no: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    side_effect: Mapped[str | None] = mapped_column(String(20))
    validation_status: Mapped[ToolValidationStatus] = mapped_column(
        SAEnum(ToolValidationStatus, name="tool_validation_status", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False,
    )
    validation_error_code: Mapped[str | None] = mapped_column(String(100))
    evaluation_facts: Mapped[dict[str, object] | None] = mapped_column(JSON)
    was_executed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    execution_status: Mapped[ToolExecutionStatus] = mapped_column(
        SAEnum(ToolExecutionStatus, name="tool_execution_status", native_enum=False,
               create_constraint=True, validate_strings=True),
        nullable=False, default=ToolExecutionStatus.NOT_EXECUTED,
    )
    error_class: Mapped[ToolErrorClass | None] = mapped_column(
        SAEnum(ToolErrorClass, name="tool_error_class", native_enum=False,
               create_constraint=True, validate_strings=True),
    )
    error_code: Mapped[str | None] = mapped_column(String(100))
    execution_latency_ms: Mapped[int | None] = mapped_column(Integer)
    execution_attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confirmation_request_id: Mapped[int | None] = mapped_column(
        ForeignKey("confirmation_requests.id", ondelete="RESTRICT"),
    )

    run: Mapped[AgentRun] = relationship(back_populates="tool_observations")
    confirmation_request: Mapped[ConfirmationRequest | None] = relationship()
