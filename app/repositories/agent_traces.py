from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    AgentRun, AgentStep, ConfirmationExecution, ConfirmationRequest, HandoffTicket,
    ToolObservation,
)


class AgentTraceRepository:
    """Persistence operations for AgentRun and AgentStep records."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def add_run(self, run: AgentRun) -> None:
        self.db.add(run)

    def get_run(self, run_id: int) -> AgentRun | None:
        return self.db.scalar(
            select(AgentRun).where(AgentRun.id == run_id)
            .options(
                selectinload(AgentRun.steps),
                selectinload(AgentRun.provider_attempts),
                selectinload(AgentRun.tool_observations).selectinload(ToolObservation.confirmation_request),
                selectinload(AgentRun.guard_events),
                selectinload(AgentRun.confirmation_requests).selectinload(ConfirmationRequest.execution),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.confirmation_request,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.output_message,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.after_sales_case,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.handoff_ticket,
                ),
                selectinload(AgentRun.handoff_tickets).selectinload(HandoffTicket.source_confirmation),
                selectinload(AgentRun.handoff_tickets).selectinload(HandoffTicket.system_message),
                selectinload(AgentRun.steps).selectinload(AgentStep.confirmation_request),
                selectinload(AgentRun.steps).selectinload(AgentStep.handoff_ticket),
            )
        )

    def get_by_trigger_message(self, trigger_message_id: int) -> AgentRun | None:
        return self.db.scalar(
            select(AgentRun).where(AgentRun.trigger_message_id == trigger_message_id)
            .options(
                selectinload(AgentRun.steps),
                selectinload(AgentRun.provider_attempts),
                selectinload(AgentRun.tool_observations).selectinload(ToolObservation.confirmation_request),
                selectinload(AgentRun.guard_events),
                selectinload(AgentRun.confirmation_requests).selectinload(ConfirmationRequest.execution),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.confirmation_request,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.output_message,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.after_sales_case,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.handoff_ticket,
                ),
                selectinload(AgentRun.handoff_tickets).selectinload(HandoffTicket.source_confirmation),
                selectinload(AgentRun.handoff_tickets).selectinload(HandoffTicket.system_message),
                selectinload(AgentRun.steps).selectinload(AgentStep.confirmation_request),
                selectinload(AgentRun.steps).selectinload(AgentStep.handoff_ticket),
            )
        )

    def list_for_conversation(self, conversation_id: int) -> list[AgentRun]:
        return list(self.db.scalars(
            select(AgentRun).where(AgentRun.conversation_id == conversation_id)
            .options(
                selectinload(AgentRun.steps),
                selectinload(AgentRun.provider_attempts),
                selectinload(AgentRun.tool_observations).selectinload(ToolObservation.confirmation_request),
                selectinload(AgentRun.guard_events),
                selectinload(AgentRun.confirmation_requests).selectinload(ConfirmationRequest.execution),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.confirmation_request,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.output_message,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.after_sales_case,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.handoff_ticket,
                ),
                selectinload(AgentRun.handoff_tickets).selectinload(HandoffTicket.source_confirmation),
                selectinload(AgentRun.handoff_tickets).selectinload(HandoffTicket.system_message),
                selectinload(AgentRun.steps).selectinload(AgentStep.confirmation_request),
                selectinload(AgentRun.steps).selectinload(AgentStep.handoff_ticket),
            )
            .order_by(AgentRun.started_at.desc(), AgentRun.id.desc())
        ))

    def get_by_confirmation(self, confirmation_id: int) -> AgentRun | None:
        return self.db.scalar(
            select(AgentRun).join(
                ConfirmationRequest, ConfirmationRequest.source_agent_run_id == AgentRun.id,
            ).where(ConfirmationRequest.id == confirmation_id)
            .options(
                selectinload(AgentRun.steps),
                selectinload(AgentRun.provider_attempts),
                selectinload(AgentRun.tool_observations).selectinload(ToolObservation.confirmation_request),
                selectinload(AgentRun.guard_events),
                selectinload(AgentRun.confirmation_requests).selectinload(ConfirmationRequest.execution),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.confirmation_request,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.output_message,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.after_sales_case,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.handoff_ticket,
                ),
                selectinload(AgentRun.handoff_tickets).selectinload(HandoffTicket.source_confirmation),
                selectinload(AgentRun.handoff_tickets).selectinload(HandoffTicket.system_message),
            )
        )

    def get_by_handoff(self, handoff_ticket_id: int) -> AgentRun | None:
        return self.db.scalar(
            select(AgentRun).join(
                HandoffTicket, HandoffTicket.source_agent_run_id == AgentRun.id,
            ).where(HandoffTicket.id == handoff_ticket_id)
            .options(
                selectinload(AgentRun.steps),
                selectinload(AgentRun.provider_attempts),
                selectinload(AgentRun.tool_observations).selectinload(ToolObservation.confirmation_request),
                selectinload(AgentRun.guard_events),
                selectinload(AgentRun.confirmation_requests).selectinload(ConfirmationRequest.execution),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.confirmation_request,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.output_message,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.after_sales_case,
                ),
                selectinload(AgentRun.confirmation_executions).selectinload(
                    ConfirmationExecution.handoff_ticket,
                ),
                selectinload(AgentRun.handoff_tickets).selectinload(HandoffTicket.source_confirmation),
                selectinload(AgentRun.handoff_tickets).selectinload(HandoffTicket.system_message),
            )
        )

    def add_step(self, step: AgentStep) -> None:
        self.db.add(step)

    def get_tool_observation(self, run_id: int, step_no: int) -> ToolObservation | None:
        return self.db.scalar(select(ToolObservation).where(
            ToolObservation.run_id == run_id, ToolObservation.step_no == step_no,
        ))

    def add_confirmation_execution(self, execution: ConfirmationExecution) -> None:
        self.db.add(execution)

    def get_step(self, run_id: int, step_no: int) -> AgentStep | None:
        return self.db.scalar(select(AgentStep).where(
            AgentStep.run_id == run_id, AgentStep.step_no == step_no,
        ))
