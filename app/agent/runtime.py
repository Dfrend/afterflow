"""Synchronous Agent turn orchestration with explicit confirmation for writes."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from pydantic import BaseModel

from app.agent.context import ContextBuilder
from app.agent.exceptions import AgentRuntimeError, InvalidLLMResponse, LLMError
from app.agent.llm.base import LLMClient
from app.agent.tools import ToolContext, ToolRegistry, ToolResult, ToolSideEffect, UnknownToolError
from app.agent.tools.builtin.handoff import RequestHandoffTool
from app.agent.types import LLMMessage, LLMResponse, LLMRole, ToolCall, ToolDefinition
from app.core.exceptions import BusinessException
from app.models import ConfirmationRequest, Message
from app.models.enums import ConversationStatus, MessageSenderType
from app.services.confirmations import ConfirmationService
from app.services.conversations import ConversationService


@dataclass(frozen=True)
class ConfirmationTurnResult:
    message: Message
    confirmation: ConfirmationRequest


class AgentRuntime:
    """Run one user turn with bounded reads or a deferred confirmed write."""

    REPEAT_LIMIT = 2

    def __init__(
        self,
        conversations: ConversationService,
        context_builder: ContextBuilder,
        llm: LLMClient,
        tools: ToolRegistry,
        confirmations: ConfirmationService | None = None,
        *,
        max_steps: int = 8,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if max_steps < 1:
            raise ValueError("max_steps must be positive")
        self.conversations = conversations
        self.context_builder = context_builder
        self.llm = llm
        self.tools = tools
        self.confirmations = confirmations
        self.max_steps = max_steps
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def process_turn(self, conversation_id: int, user_message_id: int) -> Message | ConfirmationTurnResult:
        """Persist a final answer or a pending confirmation prompt."""
        conversation = self.conversations.get_conversation_for_runtime(conversation_id)
        if conversation.status != ConversationStatus.AGENT_ACTIVE:
            raise AgentRuntimeError("CONVERSATION_NOT_AGENT_ACTIVE", "Conversation is not Agent-active")

        history = self.conversations.list_messages(conversation_id, conversation.user_id)
        if not history or history[-1].id != user_message_id or history[-1].sender_type != MessageSenderType.USER:
            raise AgentRuntimeError("INVALID_TURN_MESSAGE", "Turn must start from the latest user message")

        context = self.context_builder.build(conversation, current_time=self.clock())
        context.tools = [
            definition for definition in context.tools
            if self.tools.get(definition.name).side_effect == ToolSideEffect.READ_ONLY
            or self._is_supported_terminal_control(self.tools.get(definition.name))
            or (
                self.confirmations is not None
                and self.tools.get(definition.name).side_effect == ToolSideEffect.WRITE
                and self.tools.get(definition.name).requires_confirmation
            )
        ]
        tool_context = ToolContext(user_id=conversation.user_id, conversation_id=conversation_id)
        self.conversations.release_runtime_read_transaction()
        last_call: tuple[str, str] | None = None
        repeat_count = 0

        for step in range(self.max_steps):
            response = self._generate(context.messages, context.tools)
            if response.final_answer is not None:
                # ConversationService locks and rechecks status at write time.
                return self.conversations.add_agent_message(conversation_id, response.final_answer)

            call = response.tool_call
            if call is None:
                raise AgentRuntimeError("INVALID_LLM_RESPONSE", "LLM produced no supported result")
            try:
                tool = self.tools.get(call.name)
            except UnknownToolError:
                if step == self.max_steps - 1:
                    raise AgentRuntimeError("AGENT_MAX_STEPS", "Agent turn exceeded max_steps")
                result = ToolResult.failure("UNKNOWN_TOOL", "Requested tool is not available")
                last_call, repeat_count = None, 0
            else:
                if step == self.max_steps - 1 and not self._is_supported_terminal_control(tool):
                    raise AgentRuntimeError("AGENT_MAX_STEPS", "Agent turn exceeded max_steps")
                if tool.side_effect == ToolSideEffect.CONTROL and not self._is_supported_terminal_control(tool):
                    raise AgentRuntimeError(
                        "TOOL_NOT_READ_ONLY",
                        "This Runtime cannot execute that control tool",
                    )
                if tool.side_effect == ToolSideEffect.WRITE and (
                    not tool.requires_confirmation or self.confirmations is None
                ):
                    raise AgentRuntimeError("TOOL_NOT_READ_ONLY", "This Runtime cannot execute that tool")
                validated = self.tools.validate_arguments(call.name, call.arguments)
                if isinstance(validated, ToolResult):
                    result = validated
                    last_call, repeat_count = None, 0
                else:
                    call_key = (call.name, self._normalized_arguments(validated))
                    repeat_count = repeat_count + 1 if call_key == last_call else 1
                    if repeat_count >= self.REPEAT_LIMIT:
                        raise AgentRuntimeError("AGENT_REPEATED_TOOL_CALL", "Agent repeated the same tool call")
                    last_call = call_key
                    if tool.side_effect == ToolSideEffect.WRITE:
                        try:
                            summary = tool.confirmation_summary(tool_context, validated)
                        except BusinessException as exc:
                            result = ToolResult.failure(exc.code, exc.message)
                        else:
                            request = self.confirmations.create_request(
                                conversation_id, conversation.user_id, call.name,
                                validated.model_dump(mode="json"), summary,
                            )
                            try:
                                message = self.conversations.add_agent_message(conversation_id, summary)
                            except Exception:
                                self.confirmations.cancel(request.id, conversation.user_id)
                                raise
                            return ConfirmationTurnResult(message, request)
                    elif tool.side_effect == ToolSideEffect.CONTROL:
                        result = self._execute_control(call, tool_context)
                        if result.success:
                            return self._terminal_control_message(
                                result, conversation_id, conversation.user_id
                            )
                    else:
                        result = self._execute_read_only(call, tool_context)

            context.messages.extend([
                LLMMessage(
                    role=LLMRole.ASSISTANT,
                    content=response.tool_call_content,
                    tool_call_id=call.id,
                    tool_name=call.name,
                    arguments=call.arguments,
                    reasoning_content=response.reasoning_content,
                ),
                LLMMessage(
                    role=LLMRole.TOOL,
                    tool_call_id=call.id,
                    tool_name=call.name,
                    content=json.dumps(result.model_dump(exclude_none=True), ensure_ascii=False, sort_keys=True),
                ),
            ])
            self.conversations.release_runtime_read_transaction()

        raise AgentRuntimeError("AGENT_MAX_STEPS", "Agent turn exceeded max_steps")

    def _generate(self, messages: list[LLMMessage], tools: list[ToolDefinition]) -> LLMResponse:
        for attempt in range(2):
            try:
                response = self.llm.generate(messages, tools)
                if not isinstance(response, LLMResponse):
                    raise InvalidLLMResponse("LLM client returned an unsupported response")
                return response
            except LLMError as exc:
                if attempt == 1:
                    raise AgentRuntimeError("LLM_FAILED", "LLM failed after one retry") from exc
        raise AssertionError("unreachable")

    @staticmethod
    def _is_supported_terminal_control(tool: object) -> bool:
        return (
            isinstance(tool, RequestHandoffTool)
            and tool.name == "request_handoff"
            and tool.side_effect == ToolSideEffect.CONTROL
            and tool.terminal_on_success
        )

    def _execute_control(self, call: ToolCall, context: ToolContext) -> ToolResult:
        try:
            result = self.tools.execute(call.name, context, call.arguments)
        except Exception as exc:
            raise AgentRuntimeError(
                "CONTROL_TOOL_FAILED", "Control Tool failed before success was confirmed"
            ) from exc
        if not isinstance(result, ToolResult):
            raise AgentRuntimeError(
                "CONTROL_TOOL_RESULT_INVALID", "Control Tool returned an invalid result"
            )
        return result

    def _terminal_control_message(
        self, result: ToolResult, conversation_id: int, user_id: int
    ) -> Message:
        data = result.data
        message_id = data.get("system_message_id") if isinstance(data, dict) else None
        ticket_id = data.get("handoff_ticket_id") if isinstance(data, dict) else None
        if (
            not isinstance(message_id, int)
            or not isinstance(ticket_id, int)
            or data.get("handoff_status") != "PENDING"
            or data.get("conversation_status") != ConversationStatus.HANDOFF_PENDING.value
        ):
            raise AgentRuntimeError(
                "CONTROL_TOOL_RESULT_INVALID", "Handoff did not return its persisted notice"
            )
        try:
            message = self.conversations.get_message_for_conversation(
                message_id, conversation_id, user_id
            )
        except Exception as exc:
            raise AgentRuntimeError(
                "CONTROL_TOOL_RESULT_INVALID", "Handoff notice could not be loaded"
            ) from exc
        if message.sender_type != MessageSenderType.SYSTEM:
            raise AgentRuntimeError(
                "CONTROL_TOOL_RESULT_INVALID", "Terminal Control Tool must persist a system notice"
            )
        return message

    def _execute_read_only(self, call: ToolCall, context: ToolContext) -> ToolResult:
        for attempt in range(2):
            try:
                return self.tools.execute(call.name, context, call.arguments)
            except Exception as exc:
                if attempt == 1:
                    raise AgentRuntimeError("READ_ONLY_TOOL_FAILED", "Read-only tool failed after one retry") from exc
        raise AssertionError("unreachable")

    @staticmethod
    def _normalized_arguments(arguments: BaseModel) -> str:
        return json.dumps(arguments.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
