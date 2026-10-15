"""Best-effort Agent turn tracing and basic Trace queries."""

import logging
from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from app.models import (
    AgentRun, AgentRunStatus, AgentStep, AgentStepStatus, AgentStepType, GuardEvent,
    ProviderAttempt, ProviderAttemptStatus, ProviderErrorType, RuntimeGuardType,
    ToolErrorClass, ToolExecutionStatus, ToolObservation, ToolValidationStatus,
    ConfirmationExecution, ConfirmationExecutionStatus, ConfirmationStatus,
)
from app.repositories.agent_traces import AgentTraceRepository

logger = logging.getLogger(__name__)


class AgentTraceService:
    """Write Trace records independently from business transactions.

    Every write uses a fresh Session and commits its own transaction. Trace failures
    are logged and swallowed so Runtime business outcomes remain authoritative.
    """

    def __init__(self, session_factory: Callable[[], Session] | sessionmaker) -> None:
        self.session_factory = session_factory

    def start_run(
        self, conversation_id: int, trigger_message_id: int, provider: str, model: str | None,
        started_at: datetime,
    ) -> int | None:
        try:
            with self.session_factory() as db:
                with db.begin():
                    repository = AgentTraceRepository(db)
                    run = AgentRun(
                        conversation_id=conversation_id, trigger_message_id=trigger_message_id,
                        provider=provider, model=model, started_at=started_at,
                        status=AgentRunStatus.RUNNING, step_count=0,
                    )
                    repository.add_run(run)
                    db.flush()
                    run_id = run.id
            return run_id
        except Exception:
            logger.exception("Agent trace run creation failed")
            return None

    def record_step(
        self, run_id: int | None, step_no: int, started_at: datetime, finished_at: datetime,
        status: AgentStepStatus, response_type: AgentStepType, failure_reason: str | None = None,
        *, output_message_id: int | None = None, confirmation_request_id: int | None = None,
        handoff_ticket_id: int | None = None,
        evaluation_facts: dict[str, object] | None = None,
    ) -> None:
        if run_id is None:
            return
        try:
            with self.session_factory() as db:
                with db.begin():
                    repository = AgentTraceRepository(db)
                    repository.add_step(AgentStep(
                        run_id=run_id, step_no=step_no, started_at=started_at,
                        finished_at=finished_at, duration_ms=_duration_ms(started_at, finished_at),
                        status=status, response_type=response_type, failure_reason=failure_reason,
                        evaluation_facts=evaluation_facts,
                        output_message_id=output_message_id,
                        confirmation_request_id=confirmation_request_id,
                        handoff_ticket_id=handoff_ticket_id,
                    ))
                    run = db.get(AgentRun, run_id)
                    if run is not None:
                        run.step_count = max(run.step_count, step_no)
        except Exception:
            logger.exception("Agent trace step write failed")

    def link_step_outcome(
        self, run_id: int | None, step_no: int, *, output_message_id: int | None = None,
        confirmation_request_id: int | None = None, handoff_ticket_id: int | None = None,
    ) -> None:
        if run_id is None:
            return
        try:
            with self.session_factory() as db:
                with db.begin():
                    step = AgentTraceRepository(db).get_step(run_id, step_no)
                    if step is not None:
                        step.output_message_id = output_message_id
                        step.confirmation_request_id = confirmation_request_id
                        step.handoff_ticket_id = handoff_ticket_id
        except Exception:
            logger.exception("Agent trace step outcome link failed")

    def finish_run(
        self, run_id: int | None, status: AgentRunStatus, finished_at: datetime,
        final_error_code: str | None = None, failure_step_no: int | None = None,
        final_error_type: str | None = None,
    ) -> None:
        if run_id is None:
            return
        try:
            with self.session_factory() as db:
                with db.begin():
                    run = db.get(AgentRun, run_id)
                    if run is not None:
                        run.finished_at = finished_at
                        run.duration_ms = _duration_ms(run.started_at, finished_at)
                        run.status = status
                        run.final_error_code = final_error_code
                        run.failure_step_no = failure_step_no
                        run.final_error_type = final_error_type
        except Exception:
            logger.exception("Agent trace run completion write failed")

    def record_provider_attempt(
        self, run_id: int | None, step_no: int, attempt_no: int, provider: str,
        requested_model: str | None, started_at: datetime, finished_at: datetime,
        status: ProviderAttemptStatus, error_type: ProviderErrorType | None = None,
        provider_metadata: dict[str, object] | None = None,
    ) -> int | None:
        if run_id is None:
            return None
        metadata = provider_metadata or {}
        try:
            with self.session_factory() as db:
                with db.begin():
                    attempt = ProviderAttempt(
                        run_id=run_id, step_no=step_no, attempt_no=attempt_no,
                        provider=provider, requested_model=requested_model,
                        started_at=started_at, latency_ms=_duration_ms(started_at, finished_at),
                        status=status, error_type=error_type,
                        finish_reason=_optional_string(metadata.get("finish_reason")),
                        input_tokens=_optional_int(metadata.get("input_tokens")),
                        output_tokens=_optional_int(metadata.get("output_tokens")),
                        total_tokens=_optional_int(metadata.get("total_tokens")),
                        provider_request_id=_optional_string(metadata.get("provider_request_id")),
                        response_model=_optional_string(metadata.get("response_model")),
                    )
                    db.add(attempt)
                    db.flush()
                    run = db.get(AgentRun, run_id)
                    if run is not None:
                        run.provider_attempt_count += 1
                    attempt_id = attempt.id
            return attempt_id
        except Exception:
            logger.exception("Provider attempt observation write failed")
            return None

    def start_tool_observation(
        self, run_id: int | None, step_no: int, tool_name: str, side_effect: str | None,
        validation_status: ToolValidationStatus, validation_error_code: str | None = None,
        error_class: ToolErrorClass | None = None,
        *, evaluation_facts: dict[str, object] | None = None,
    ) -> int | None:
        if run_id is None:
            return None
        try:
            with self.session_factory() as db:
                with db.begin():
                    observation = ToolObservation(
                        run_id=run_id, step_no=step_no, tool_name=tool_name,
                        side_effect=side_effect, validation_status=validation_status,
                        validation_error_code=validation_error_code,
                        evaluation_facts=evaluation_facts,
                        error_class=error_class,
                        error_code=validation_error_code if error_class is not None else None,
                        was_executed=False, execution_status=ToolExecutionStatus.NOT_EXECUTED,
                        execution_attempt_count=0, retry_count=0,
                    )
                    db.add(observation)
                    db.flush()
                    run = db.get(AgentRun, run_id)
                    if run is not None and validation_status != ToolValidationStatus.NOT_RUN:
                        run.tool_validation_count += 1
                    observation_id = observation.id
            return observation_id
        except Exception:
            logger.exception("Tool validation observation write failed")
            return None

    def finish_tool_observation(
        self, observation_id: int | None, *, was_executed: bool,
        execution_status: ToolExecutionStatus = ToolExecutionStatus.NOT_EXECUTED,
        error_class: ToolErrorClass | None = None, error_code: str | None = None,
        execution_latency_ms: int | None = None, execution_attempt_count: int = 0,
        retry_count: int = 0, result_facts: dict[str, object] | None = None,
    ) -> None:
        if observation_id is None:
            return
        try:
            with self.session_factory() as db:
                with db.begin():
                    observation = db.get(ToolObservation, observation_id)
                    if observation is None:
                        return
                    was_previously_executed = observation.was_executed
                    observation.was_executed = was_executed
                    observation.execution_status = execution_status
                    observation.error_class = error_class
                    observation.error_code = error_code
                    observation.execution_latency_ms = execution_latency_ms
                    observation.execution_attempt_count = execution_attempt_count
                    observation.retry_count = retry_count
                    if result_facts is not None:
                        evaluation_facts = dict(observation.evaluation_facts or {})
                        evaluation_facts["result"] = result_facts
                        observation.evaluation_facts = evaluation_facts
                    run = db.get(AgentRun, observation.run_id)
                    if run is not None:
                        if was_executed and not was_previously_executed:
                            run.tool_execution_count += 1
                            run.tool_retry_count += retry_count
        except Exception:
            logger.exception("Tool execution observation write failed")

    def link_tool_confirmation(
        self, run_id: int | None, step_no: int, confirmation_request_id: int,
    ) -> None:
        if run_id is None:
            return
        try:
            with self.session_factory() as db:
                with db.begin():
                    observation = AgentTraceRepository(db).get_tool_observation(run_id, step_no)
                    if observation is not None:
                        observation.confirmation_request_id = confirmation_request_id
        except Exception:
            logger.exception("Tool proposal confirmation link failed")

    def record_confirmation_execution(
        self, confirmation_request_id: int, source_agent_run_id: int | None,
        tool_name: str, started_at: datetime, finished_at: datetime,
        status: ConfirmationExecutionStatus, error_code: str | None,
        confirmation_status: ConfirmationStatus, error_class: ToolErrorClass | None = None,
        output_message_id: int | None = None,
        after_sales_case_id: int | None = None, handoff_ticket_id: int | None = None,
    ) -> None:
        try:
            with self.session_factory() as db:
                with db.begin():
                    AgentTraceRepository(db).add_confirmation_execution(ConfirmationExecution(
                        confirmation_request_id=confirmation_request_id,
                        source_agent_run_id=source_agent_run_id,
                        tool_name=tool_name, started_at=started_at, finished_at=finished_at,
                        duration_ms=_duration_ms(started_at, finished_at), status=status,
                        error_code=error_code, error_class=error_class,
                        confirmation_status=confirmation_status,
                        output_message_id=output_message_id,
                        after_sales_case_id=after_sales_case_id,
                        handoff_ticket_id=handoff_ticket_id,
                    ))
        except Exception:
            logger.exception("Confirmation execution observation write failed")

    def record_guard_event(
        self, run_id: int | None, step_no: int, guard_type: RuntimeGuardType,
        triggered_at: datetime, error_code: str | None = None,
        provider_attempt_id: int | None = None,
    ) -> None:
        if run_id is None:
            return
        try:
            with self.session_factory() as db:
                with db.begin():
                    db.add(GuardEvent(
                        run_id=run_id, step_no=step_no, guard_type=guard_type,
                        triggered_at=triggered_at, error_code=error_code,
                        provider_attempt_id=provider_attempt_id,
                    ))
                    run = db.get(AgentRun, run_id)
                    if run is not None:
                        run.guard_trigger_count += 1
        except Exception:
            logger.exception("Runtime guard observation write failed")

    def get_run(self, run_id: int) -> AgentRun | None:
        with self.session_factory() as db:
            return AgentTraceRepository(db).get_run(run_id)

    def get_by_trigger_message(self, trigger_message_id: int) -> AgentRun | None:
        with self.session_factory() as db:
            return AgentTraceRepository(db).get_by_trigger_message(trigger_message_id)

    def list_for_conversation(self, conversation_id: int) -> list[AgentRun]:
        with self.session_factory() as db:
            return AgentTraceRepository(db).list_for_conversation(conversation_id)

    def get_by_confirmation(self, confirmation_id: int) -> AgentRun | None:
        with self.session_factory() as db:
            return AgentTraceRepository(db).get_by_confirmation(confirmation_id)

    def get_by_handoff(self, handoff_ticket_id: int) -> AgentRun | None:
        with self.session_factory() as db:
            return AgentTraceRepository(db).get_by_handoff(handoff_ticket_id)


def _optional_string(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _duration_ms(started_at: datetime, finished_at: datetime) -> int:
    # SQLite returns timezone-aware columns as naive datetimes; keep the stored
    # UTC wall time comparable with Runtime's aware UTC clock values.
    if started_at.tzinfo is None and finished_at.tzinfo is not None:
        started_at = started_at.replace(tzinfo=finished_at.tzinfo)
    elif finished_at.tzinfo is None and started_at.tzinfo is not None:
        finished_at = finished_at.replace(tzinfo=started_at.tzinfo)
    return max(0, int((finished_at - started_at).total_seconds() * 1000))
