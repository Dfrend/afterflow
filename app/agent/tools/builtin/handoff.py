"""The registered terminal Control Tool for requesting human handoff."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.agent.tools.base import Tool, ToolContext, ToolSideEffect
from app.agent.tools.results import ToolResult
from app.models import HandoffOrigin, HandoffReason
from app.services.handoff_workflows import HandoffWorkflowService


class RequestHandoffArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Literal[
        "USER_REQUEST",
        "KNOWLEDGE_INSUFFICIENT",
        "AGENT_CANNOT_RESOLVE",
    ]
    summary: str = Field(min_length=1, max_length=2000)

    @field_validator("summary")
    @classmethod
    def nonblank_summary(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("summary 不能为空")
        return value


class RequestHandoffTool(Tool):
    name = "request_handoff"
    description = (
        "Request a human support handoff when the user explicitly asks for a human "
        "(USER_REQUEST), the available knowledge cannot support a reliable answer "
        "(KNOWLEDGE_INSUFFICIENT), or you cannot reliably resolve the request "
        "(AGENT_CANNOT_RESOLVE). Provide a concise factual summary. Do not "
        "claim that handoff succeeded until this Tool returns success."
    )
    input_model = RequestHandoffArguments
    side_effect = ToolSideEffect.CONTROL
    terminal_on_success = True

    def __init__(self, workflow: HandoffWorkflowService) -> None:
        self.workflow = workflow

    def execute(
        self, context: ToolContext, arguments: RequestHandoffArguments
    ) -> ToolResult:
        result = self.workflow.request_handoff(
            user_id=context.user_id,
            conversation_id=context.conversation_id,
            reason=HandoffReason(arguments.reason),
            summary=arguments.summary,
            system_message="已为您转接人工客服，请稍候。",
            origin=HandoffOrigin.AGENT_CONTROL,
            source_agent_run_id=context.agent_run_id,
            source_agent_step_no=context.agent_step_no,
        )
        if result.system_message is None:
            raise RuntimeError("Handoff committed without its required system notice")
        return ToolResult.ok({
            "handoff_ticket_id": result.ticket.id,
            "handoff_status": result.ticket.status.value,
            "conversation_status": "HANDOFF_PENDING",
            "system_message_id": result.system_message.id,
        })


__all__ = ["RequestHandoffArguments", "RequestHandoffTool"]
