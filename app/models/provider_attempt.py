from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ProviderAttemptStatus, ProviderErrorType

if TYPE_CHECKING:
    from app.models.agent_run import AgentRun


class ProviderAttempt(Base):
    """One actual LLM client request, including a failed retry attempt."""

    __tablename__ = "provider_attempts"
    __table_args__ = (
        UniqueConstraint("run_id", "step_no", "attempt_no", name="uq_provider_attempts_run_step_attempt"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    step_no: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    requested_model: Mapped[str | None] = mapped_column(String(200))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[ProviderAttemptStatus] = mapped_column(
        SAEnum(ProviderAttemptStatus, name="provider_attempt_status", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False,
    )
    error_type: Mapped[ProviderErrorType | None] = mapped_column(
        SAEnum(ProviderErrorType, name="provider_error_type", native_enum=False,
               create_constraint=True, validate_strings=True),
    )
    finish_reason: Mapped[str | None] = mapped_column(String(100))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    total_tokens: Mapped[int | None] = mapped_column(Integer)
    provider_request_id: Mapped[str | None] = mapped_column(String(200))
    response_model: Mapped[str | None] = mapped_column(String(200))

    run: Mapped[AgentRun] = relationship(back_populates="provider_attempts")
