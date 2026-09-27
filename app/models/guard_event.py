from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import RuntimeGuardType

if TYPE_CHECKING:
    from app.models.agent_run import AgentRun
    from app.models.provider_attempt import ProviderAttempt


class GuardEvent(Base):
    """One observed Runtime or response validation guard trigger."""

    __tablename__ = "guard_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    step_no: Mapped[int] = mapped_column(Integer, nullable=False)
    guard_type: Mapped[RuntimeGuardType] = mapped_column(
        SAEnum(RuntimeGuardType, name="runtime_guard_type", native_enum=False,
               create_constraint=True, validate_strings=True), nullable=False,
    )
    triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(100))
    provider_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("provider_attempts.id", ondelete="RESTRICT"),
    )

    run: Mapped[AgentRun] = relationship(back_populates="guard_events")
    provider_attempt: Mapped[ProviderAttempt | None] = relationship()
