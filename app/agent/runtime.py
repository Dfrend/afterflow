"""Synchronous Agent turn orchestration with explicit confirmation for writes."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import sessionmaker

from app.agent.context import ContextBuilder
from app.agent.exceptions import AgentRuntimeError, InvalidLLMResponse, LLMError
from app.agent.llm.base import LLMClient
from app.agent.tools import ToolContext, ToolRegistry, ToolResult, ToolSideEffect, UnknownToolError
from app.agent.tools.builtin.handoff import RequestHandoffTool
from app.agent.types import LLMMessage, LLMResponse, LLMRole, ToolCall, ToolDefinition
from app.core.exceptions import BusinessException
from app.models import ConfirmationRequest, Message
from app.schemas.knowledge import KnowledgeScope
from app.schemas.knowledge_evidence import KnowledgeEvidence
from app.schemas.knowledge_retrieval import KnowledgeScopeFilter
from app.services.knowledge import stable_scope_key
from app.models.enums import (
    AgentRunStatus, AgentStepStatus, AgentStepType, ConversationStatus, MessageSenderType,
    ProviderAttemptStatus, ProviderErrorType, RuntimeGuardType, ToolErrorClass,
    ToolExecutionStatus, ToolValidationStatus,
)
from app.services.confirmations import ConfirmationService
from app.services.conversations import ConversationService
from app.services.agent_traces import AgentTraceService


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
        trace_service: AgentTraceService | None = None,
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
        self.traces = trace_service or AgentTraceService(sessionmaker(
            bind=conversations.db.get_bind(), autoflush=False, expire_on_commit=False,
        ))

    def process_turn(self, conversation_id: int, user_message_id: int) -> Message | ConfirmationTurnResult:
        """Persist a final answer or a pending confirmation prompt."""
        conversation = self.conversations.get_conversation_for_runtime(conversation_id)
        if conversation.status != ConversationStatus.AGENT_ACTIVE:
            raise AgentRuntimeError("CONVERSATION_NOT_AGENT_ACTIVE", "Conversation is not Agent-active")

        history = self.conversations.list_messages(conversation_id, conversation.user_id)
        if not history or history[-1].id != user_message_id or history[-1].sender_type != MessageSenderType.USER:
            raise AgentRuntimeError("INVALID_TURN_MESSAGE", "Turn must start from the latest user message")

        run_started_at = self.clock()
        try:
            provider = getattr(self.llm, "provider_name", self.llm.__class__.__name__)
            model = getattr(self.llm, "model_name", None)
        except Exception:
            # Provider metadata is observational and must not block the turn.
            provider, model = self.llm.__class__.__name__, None
        run_id = self.traces.start_run(
            conversation_id, user_message_id, provider, model, run_started_at,
        )
        step_no = 0
        step_started_at: datetime | None = None
        response_type = AgentStepType.FAILED
        step_recorded = True

        def record_step(
            status: AgentStepStatus,
            result_type: AgentStepType | None = None,
            failure_reason: str | None = None,
            *,
            output_message_id: int | None = None,
            confirmation_request_id: int | None = None,
            handoff_ticket_id: int | None = None,
            evaluation_facts: dict[str, object] | None = None,
        ) -> None:
            nonlocal step_recorded
            if step_started_at is None:
                return
            self.traces.record_step(
                run_id, step_no, step_started_at, self.clock(), status,
                result_type or response_type, failure_reason,
                output_message_id=output_message_id,
                confirmation_request_id=confirmation_request_id,
                handoff_ticket_id=handoff_ticket_id,
                evaluation_facts=evaluation_facts,
            )
            step_recorded = True

        def record_guard(
            guard_type: RuntimeGuardType, error_code: str | None = None,
            provider_attempt_id: int | None = None,
        ) -> None:
            self.traces.record_guard_event(
                run_id, step_no, guard_type, self.clock(), error_code, provider_attempt_id,
            )

        try:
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
            # This collection is deliberately local to process_turn; prior-turn evidence
            # can never be attributed to the current final answer.
            current_turn_evidence: dict[str, KnowledgeEvidence] = {}
            current_turn_retrieval_methods: list[str] = []

            for step in range(self.max_steps):
                step_no = step + 1
                step_started_at = self.clock()
                response_type = AgentStepType.FAILED
                step_recorded = False
                try:
                    response = self._generate(
                        context.messages, context.tools, run_id, step_no, provider, model,
                    )
                except Exception as exc:
                    record_step(AgentStepStatus.FAILED, AgentStepType.FAILED, self._trace_error_code(exc))
                    raise

                if response.answer is not None:
                    response_type = AgentStepType.FINAL_ANSWER
                    used_evidence_ids = response.used_evidence_ids
                    retrieved = list(current_turn_evidence.values())
                    attribution_facts = {
                        "retrieved_document_ids": list(dict.fromkeys(item.document_id for item in retrieved)),
                        "retrieved_chunk_ids": [item.chunk_id for item in retrieved],
                        "retrieved_evidence_ids": list(current_turn_evidence),
                        "used_evidence_ids": list(used_evidence_ids),
                        "retrieval_method": list(current_turn_retrieval_methods),
                    }
                    attribution_error: tuple[str, str] | None = None
                    if len(used_evidence_ids) != len(set(used_evidence_ids)):
                        attribution_error = (
                            "DUPLICATE_EVIDENCE_ID", "Final answer contains duplicate evidence IDs",
                        )
                    elif any(item not in current_turn_evidence for item in used_evidence_ids):
                        attribution_error = (
                            "EVIDENCE_NOT_RETRIEVED_THIS_TURN",
                            "Final answer references evidence not retrieved during this turn",
                        )
                    if attribution_error is not None:
                        error_code, message = attribution_error
                        record_guard(RuntimeGuardType.INVALID_LLM_RESPONSE, error_code)
                        record_step(
                            AgentStepStatus.FAILED, AgentStepType.FINAL_ANSWER,
                            "INVALID_EVIDENCE_ATTRIBUTION", evaluation_facts=attribution_facts,
                        )
                        raise AgentRuntimeError("INVALID_EVIDENCE_ATTRIBUTION", message)
                    record_step(AgentStepStatus.COMPLETED, evaluation_facts=attribution_facts)
                    message = self.conversations.add_agent_message(conversation_id, response.answer)
                    self.traces.link_step_outcome(
                        run_id, step_no, output_message_id=message.id,
                    )
                    self.traces.finish_run(run_id, AgentRunStatus.COMPLETED, self.clock())
                    return message

                call = response.tool_call
                if call is None:
                    raise AgentRuntimeError("INVALID_LLM_RESPONSE", "LLM produced no supported result")
                response_type = AgentStepType.TOOL_CALL
                evaluation_facts = self._tool_evaluation_input_facts(call.name, call.arguments)
                record_step(AgentStepStatus.COMPLETED)
                try:
                    tool = self.tools.get(call.name)
                except UnknownToolError:
                    observation_id = self.traces.start_tool_observation(
                        run_id, step_no, call.name, None,
                        ToolValidationStatus.UNKNOWN_TOOL, "UNKNOWN_TOOL",
                        ToolErrorClass.TOOL_VALIDATION_ERROR,
                        evaluation_facts=evaluation_facts,
                    )
                    record_guard(RuntimeGuardType.UNKNOWN_TOOL, "UNKNOWN_TOOL")
                    if step == self.max_steps - 1:
                        record_guard(RuntimeGuardType.MAX_STEPS, "AGENT_MAX_STEPS")
                        raise AgentRuntimeError("AGENT_MAX_STEPS", "Agent turn exceeded max_steps")
                    result = ToolResult.failure("UNKNOWN_TOOL", "Requested tool is not available")
                    last_call, repeat_count = None, 0
                else:
                    if step == self.max_steps - 1 and not self._is_supported_terminal_control(tool):
                        self.traces.start_tool_observation(
                            run_id, step_no, call.name, tool.side_effect.value,
                            ToolValidationStatus.NOT_RUN, "AGENT_MAX_STEPS",
                            evaluation_facts=evaluation_facts,
                        )
                        record_guard(RuntimeGuardType.MAX_STEPS, "AGENT_MAX_STEPS")
                        raise AgentRuntimeError("AGENT_MAX_STEPS", "Agent turn exceeded max_steps")
                    if tool.side_effect == ToolSideEffect.CONTROL and not self._is_supported_terminal_control(tool):
                        self.traces.start_tool_observation(
                            run_id, step_no, call.name, tool.side_effect.value,
                            ToolValidationStatus.NOT_RUN, "TOOL_NOT_READ_ONLY",
                            ToolErrorClass.TOOL_VALIDATION_ERROR,
                            evaluation_facts=evaluation_facts,
                        )
                        raise AgentRuntimeError(
                            "TOOL_NOT_READ_ONLY",
                            "This Runtime cannot execute that control tool",
                        )
                    if tool.side_effect == ToolSideEffect.WRITE and (
                        not tool.requires_confirmation or self.confirmations is None
                    ):
                        self.traces.start_tool_observation(
                            run_id, step_no, call.name, tool.side_effect.value,
                            ToolValidationStatus.NOT_RUN, "TOOL_NOT_READ_ONLY",
                            ToolErrorClass.TOOL_VALIDATION_ERROR,
                            evaluation_facts=evaluation_facts,
                        )
                        raise AgentRuntimeError("TOOL_NOT_READ_ONLY", "This Runtime cannot execute that tool")
                    if call.name in {"get_product", "get_order", "list_user_orders"} or (
                        call.name == "get_related_knowledge"
                        and any(call.arguments.get(key) is not None for key in ("product_id", "order_item_id"))
                    ):
                        # Starting another identity lookup invalidates the prior
                        # target even if validation/permission/retry later fails.
                        tool_context = tool_context.model_copy(update={"trusted_knowledge_scopes": (
                            KnowledgeScopeFilter(scope=KnowledgeScope.PLATFORM, scope_key="afterflow"),
                        )})
                    validated = self.tools.validate_arguments(call.name, call.arguments)
                    if isinstance(validated, ToolResult):
                        observation_id = self.traces.start_tool_observation(
                            run_id, step_no, call.name, tool.side_effect.value,
                            ToolValidationStatus.INVALID_ARGUMENTS,
                            validated.error.code if validated.error is not None else "TOOL_ARGUMENTS_INVALID",
                            ToolErrorClass.TOOL_VALIDATION_ERROR,
                            evaluation_facts=evaluation_facts,
                        )
                        record_guard(
                            RuntimeGuardType.INVALID_TOOL_ARGUMENTS,
                            validated.error.code if validated.error is not None else "TOOL_ARGUMENTS_INVALID",
                        )
                        result = validated
                        last_call, repeat_count = None, 0
                    else:
                        observation_id = self.traces.start_tool_observation(
                            run_id, step_no, call.name, tool.side_effect.value,
                            ToolValidationStatus.VALID,
                            evaluation_facts=evaluation_facts,
                        )
                        call_key = (call.name, self._normalized_arguments(validated))
                        repeat_count = repeat_count + 1 if call_key == last_call else 1
                        if repeat_count >= self.REPEAT_LIMIT:
                            self.traces.finish_tool_observation(
                                observation_id, was_executed=False,
                                error_code="AGENT_REPEATED_TOOL_CALL",
                            )
                            record_guard(
                                RuntimeGuardType.REPEATED_TOOL_CALL, "AGENT_REPEATED_TOOL_CALL",
                            )
                            raise AgentRuntimeError(
                                "AGENT_REPEATED_TOOL_CALL", "Agent repeated the same tool call"
                            )
                        last_call = call_key
                        if tool.side_effect == ToolSideEffect.WRITE:
                            try:
                                summary = tool.confirmation_summary(tool_context, validated)
                            except BusinessException as exc:
                                self.traces.finish_tool_observation(
                                    observation_id, was_executed=False,
                                    error_class=ToolErrorClass.TOOL_BUSINESS_ERROR,
                                    error_code=exc.code,
                                )
                                result = ToolResult.failure(exc.code, exc.message)
                            else:
                                request = self.confirmations.create_request(
                                    conversation_id, conversation.user_id, call.name,
                                    validated.model_dump(mode="json"), summary,
                                    source_agent_run_id=run_id,
                                    source_agent_step_no=step_no if run_id is not None else None,
                                )
                                try:
                                    message = self.conversations.add_agent_message(conversation_id, summary)
                                except Exception:
                                    self.confirmations.cancel(request.id, conversation.user_id)
                                    raise
                                self.traces.finish_tool_observation(
                                    observation_id, was_executed=False,
                                    result_facts={
                                        "confirmation_status": "PENDING",
                                        "confirmation_request_id": request.id,
                                    },
                                )
                                self.traces.link_tool_confirmation(run_id, step_no, request.id)
                                self.traces.link_step_outcome(
                                    run_id, step_no, output_message_id=message.id,
                                    confirmation_request_id=request.id,
                                )
                                self.traces.finish_run(
                                    run_id, AgentRunStatus.WAITING_CONFIRMATION, self.clock(),
                                )
                                return ConfirmationTurnResult(message, request)
                        elif tool.side_effect == ToolSideEffect.CONTROL:
                            execution_started_at = self.clock()
                            try:
                                control_context = ToolContext(
                                    user_id=conversation.user_id,
                                    conversation_id=conversation_id,
                                    agent_run_id=run_id,
                                    agent_step_no=step_no if run_id is not None else None,
                                )
                                result = self._execute_control(call, control_context)
                            except Exception as exc:
                                self.traces.finish_tool_observation(
                                    observation_id, was_executed=True,
                                    execution_status=ToolExecutionStatus.TECHNICAL_ERROR,
                                    error_class=ToolErrorClass.TOOL_TECHNICAL_ERROR,
                                    error_code=self._trace_error_code(exc),
                                    execution_latency_ms=self._elapsed_ms(execution_started_at),
                                    execution_attempt_count=1,
                                )
                                raise
                            self.traces.finish_tool_observation(
                                observation_id, was_executed=True,
                                execution_status=(ToolExecutionStatus.SUCCEEDED if result.success
                                                  else ToolExecutionStatus.BUSINESS_ERROR),
                                error_class=(None if result.success else ToolErrorClass.TOOL_BUSINESS_ERROR),
                                error_code=(None if result.success or result.error is None
                                            else result.error.code),
                                execution_latency_ms=self._elapsed_ms(execution_started_at),
                                execution_attempt_count=1,
                                result_facts=self._tool_evaluation_result_facts(call.name, result),
                            )
                            if result.success:
                                message = self._terminal_control_message(
                                    result, conversation_id, conversation.user_id
                                )
                                data = result.data
                                ticket_id = data.get("handoff_ticket_id") if isinstance(data, dict) else None
                                self.traces.link_step_outcome(
                                    run_id, step_no, output_message_id=message.id,
                                    handoff_ticket_id=ticket_id if isinstance(ticket_id, int) else None,
                                )
                                self.traces.finish_run(
                                    run_id, AgentRunStatus.HANDED_OFF, self.clock(),
                                )
                                return message
                        else:
                            result = self._execute_read_only(
                                call, tool_context, observation_id=observation_id,
                            )

                if result.success:
                    if call.name in {"get_related_knowledge", "search_knowledge"}:
                        self._collect_turn_evidence(
                            current_turn_evidence, current_turn_retrieval_methods, result.data,
                        )
                    tool_context = self._update_trusted_knowledge_scopes(
                        tool_context, call.name, result.data,
                    )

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
                if step == self.max_steps - 1:
                    record_guard(RuntimeGuardType.MAX_STEPS, "AGENT_MAX_STEPS")
                    raise AgentRuntimeError("AGENT_MAX_STEPS", "Agent turn exceeded max_steps")
                self.conversations.release_runtime_read_transaction()

            record_guard(RuntimeGuardType.MAX_STEPS, "AGENT_MAX_STEPS")
            raise AgentRuntimeError("AGENT_MAX_STEPS", "Agent turn exceeded max_steps")
        except Exception as exc:
            if not step_recorded and step_started_at is not None:
                record_step(
                    AgentStepStatus.FAILED, response_type, self._trace_error_code(exc),
                )
            self.traces.finish_run(
                run_id, AgentRunStatus.FAILED, self.clock(), self._trace_error_code(exc),
                failure_step_no=step_no if step_started_at is not None else None,
                final_error_type=self._trace_error_type(exc),
            )
            raise

    @staticmethod
    def _trace_error_code(exc: Exception) -> str:
        code = getattr(exc, "code", None)
        return code if isinstance(code, str) and code else "UNKNOWN_ERROR"

    def _generate(
        self, messages: list[LLMMessage], tools: list[ToolDefinition], run_id: int | None,
        step_no: int, provider: str, requested_model: str | None,
    ) -> LLMResponse:
        for attempt in range(2):
            attempt_no = attempt + 1
            started_at = self.clock()
            try:
                response = self.llm.generate(messages, tools)
                if not isinstance(response, LLMResponse):
                    raise InvalidLLMResponse("LLM client returned an unsupported response")
            except LLMError as exc:
                attempt_id = self.traces.record_provider_attempt(
                    run_id, step_no, attempt_no, provider, requested_model, started_at, self.clock(),
                    ProviderAttemptStatus.FAILED,
                    self._provider_error_type(exc.error_type), exc.provider_metadata,
                )
                if exc.guard_name:
                    guard_name = (RuntimeGuardType.MULTI_TOOL_RESPONSE
                                  if exc.guard_name == "MULTI_TOOL_RESPONSE"
                                  else RuntimeGuardType.INVALID_LLM_RESPONSE)
                    self.traces.record_guard_event(
                        run_id, step_no, guard_name, self.clock(),
                        exc.error_type, attempt_id,
                    )
                if attempt == 1:
                    raise AgentRuntimeError("LLM_FAILED", "LLM failed after one retry") from exc
            except Exception:
                self.traces.record_provider_attempt(
                    run_id, step_no, attempt_no, provider, requested_model, started_at, self.clock(),
                    ProviderAttemptStatus.FAILED, ProviderErrorType.PROVIDER_ERROR,
                )
                raise
            else:
                self.traces.record_provider_attempt(
                    run_id, step_no, attempt_no, provider, requested_model, started_at, self.clock(),
                    ProviderAttemptStatus.SUCCEEDED, None, self._response_metadata(response),
                )
                return response
        raise AssertionError("unreachable")

    @staticmethod
    def _provider_error_type(error_type: str) -> ProviderErrorType:
        try:
            return ProviderErrorType(error_type)
        except ValueError:
            return ProviderErrorType.PROVIDER_ERROR

    @staticmethod
    def _response_metadata(response: LLMResponse) -> dict[str, object]:
        return {
            "provider_request_id": response.provider_request_id,
            "response_model": response.response_model,
            "finish_reason": response.finish_reason,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "total_tokens": response.total_tokens,
        }

    @staticmethod
    def _trace_error_type(exc: Exception) -> str:
        if isinstance(exc, LLMError):
            return exc.error_type
        if isinstance(exc, AgentRuntimeError):
            if exc.code == "AGENT_MAX_STEPS":
                return "RUNTIME_MAX_STEPS"
            if exc.code == "AGENT_REPEATED_TOOL_CALL":
                return "RUNTIME_REPEATED_TOOL"
            if exc.code == "LLM_FAILED":
                cause = exc.__cause__
                return cause.error_type if isinstance(cause, LLMError) else "PROVIDER_ERROR"
            if exc.code in {"READ_ONLY_TOOL_FAILED", "CONTROL_TOOL_FAILED"}:
                return "TOOL_TECHNICAL_ERROR"
            if exc.code in {"TOOL_NOT_READ_ONLY", "INVALID_LLM_RESPONSE", "INVALID_EVIDENCE_ATTRIBUTION",
                            "KNOWLEDGE_EVIDENCE_INVALID"}:
                return "TOOL_VALIDATION_ERROR" if exc.code == "TOOL_NOT_READ_ONLY" else "INVALID_LLM_RESPONSE"
        return "UNKNOWN_ERROR"

    def _elapsed_ms(self, started_at: datetime) -> int:
        return max(0, int((self.clock() - started_at).total_seconds() * 1000))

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

    def _execute_read_only(
        self, call: ToolCall, context: ToolContext, *, observation_id: int | None = None,
    ) -> ToolResult:
        started_at = self.clock()
        attempt_count = 0
        recovered_failure = False
        for attempt in range(2):
            attempt_count += 1
            try:
                result = self.tools.execute(call.name, context, call.arguments)
            except Exception as exc:
                recovered_failure = True
                if attempt == 1:
                    self.traces.finish_tool_observation(
                        observation_id, was_executed=True,
                        execution_status=ToolExecutionStatus.TECHNICAL_ERROR,
                        error_class=ToolErrorClass.TOOL_TECHNICAL_ERROR,
                        error_code="READ_ONLY_TOOL_FAILED",
                        execution_latency_ms=self._elapsed_ms(started_at),
                        execution_attempt_count=attempt_count,
                        retry_count=attempt_count - 1,
                    )
                    raise AgentRuntimeError(
                        "READ_ONLY_TOOL_FAILED", "Read-only tool failed after one retry"
                    ) from exc
            else:
                is_business_error = not result.success
                self.traces.finish_tool_observation(
                    observation_id, was_executed=True,
                    execution_status=(ToolExecutionStatus.BUSINESS_ERROR if is_business_error
                                      else ToolExecutionStatus.SUCCEEDED),
                    error_class=(ToolErrorClass.TOOL_BUSINESS_ERROR if is_business_error
                                 else ToolErrorClass.TOOL_TECHNICAL_ERROR if recovered_failure else None),
                    error_code=(result.error.code if is_business_error and result.error is not None
                                else "TOOL_TECHNICAL_ERROR" if recovered_failure else None),
                    execution_latency_ms=self._elapsed_ms(started_at),
                    execution_attempt_count=attempt_count,
                    retry_count=attempt_count - 1,
                    result_facts=self._tool_evaluation_result_facts(call.name, result),
                )
                return result
        raise AssertionError("unreachable")

    @staticmethod
    def _collect_turn_evidence(
        evidence_by_id: dict[str, KnowledgeEvidence], retrieval_methods: list[str], data: object,
    ) -> None:
        """Add only a fully validated successful Knowledge Tool result to this turn."""
        try:
            if not isinstance(data, list):
                raise ValueError("Knowledge Tool result must be a list")
            validated = [KnowledgeEvidence.model_validate(item) for item in data]
        except (ValidationError, ValueError, TypeError) as exc:
            raise AgentRuntimeError(
                "KNOWLEDGE_EVIDENCE_INVALID", "Knowledge Tool returned invalid evidence",
            ) from exc

        for evidence in validated:
            evidence_by_id.setdefault(evidence.evidence_id, evidence)
            method = evidence.retrieval_method.value
            if method not in retrieval_methods:
                retrieval_methods.append(method)

    @staticmethod
    def _update_trusted_knowledge_scopes(
        context: ToolContext, tool_name: str, data: object,
    ) -> ToolContext:
        """Replace turn-local identity only after a successful Business Tool result.

        Knowledge evidence is not an identity source. Multiple distinct products
        or purchase stores require a narrower business lookup, never last-item wins.
        """
        if tool_name not in {"get_product", "get_order", "list_user_orders"}:
            return context

        platform = KnowledgeScopeFilter(scope=KnowledgeScope.PLATFORM, scope_key="afterflow")

        def product_scopes(product: object, store_key: object = None) -> tuple[KnowledgeScopeFilter, ...]:
            if not isinstance(product, dict):
                return ()
            key = product.get("knowledge_key")
            if not isinstance(key, str) or not key.strip():
                return ()
            scopes = [platform, KnowledgeScopeFilter(scope=KnowledgeScope.PRODUCT, scope_key=key)]
            for scope, field in [(KnowledgeScope.BRAND, "brand"), (KnowledgeScope.CATEGORY, "category")]:
                value = product.get(field)
                if isinstance(value, str) and value.strip():
                    scopes.append(KnowledgeScopeFilter(scope=scope, scope_key=stable_scope_key(value)))
            if isinstance(store_key, str) and store_key.strip():
                scopes.append(KnowledgeScopeFilter(scope=KnowledgeScope.STORE, scope_key=store_key))
            return tuple(scopes)

        candidates = []
        if tool_name == "get_product":
            candidates = [product_scopes(data)]
        else:
            orders = [data] if tool_name == "get_order" else data
            if isinstance(orders, list):
                for order in orders:
                    if not isinstance(order, dict) or not isinstance(order.get("items"), list):
                        candidates.append(())
                        continue
                    for item in order["items"]:
                        candidates.append(product_scopes(item.get("product"), item.get("store_key"))
                                          if isinstance(item, dict) else ())
        # A missing/ambiguous result invalidates the old target. In particular a
        # new product cannot inherit the previous product's brand/category/store.
        distinct = set(candidates)
        scopes = next(iter(distinct)) if len(distinct) == 1 and () not in distinct else (platform,)
        ordered = tuple(sorted(scopes, key=lambda item: list(KnowledgeScope).index(item.scope)))
        return context.model_copy(update={"trusted_knowledge_scopes": ordered})

    @staticmethod
    def _tool_evaluation_input_facts(tool_name: str, arguments: dict[str, object]) -> dict[str, object]:
        """Keep only non-free-text fields needed by deterministic Evaluators."""
        allowed = {
            "list_user_orders": (),
            "get_order": ("order_id",),
            "get_product": ("product_id",),
            "list_after_sales_cases": (),
            "get_after_sales_case": ("case_id",),
            "check_after_sales_eligibility": ("order_item_id", "after_sales_type"),
            "get_related_knowledge": ("product_id", "order_item_id", "knowledge_type", "topic"),
            "search_knowledge": ("knowledge_type", "topic", "top_k", "search_scope"),
            "create_self_service_case": ("order_item_id", "after_sales_type"),
            "submit_warranty_service": ("order_item_id",),
            "request_handoff": ("reason",),
        }.get(tool_name, ())
        facts: dict[str, object] = {}
        for key in allowed:
            value = arguments.get(key)
            if value is None or isinstance(value, (str, int, float, bool)):
                facts[key] = value
        return {"arguments": facts}

    @staticmethod
    def _tool_evaluation_result_facts(tool_name: str, result: ToolResult) -> dict[str, object]:
        if not result.success:
            return {"success": False, "error_code": result.error.code if result.error else None}
        data = result.data
        if tool_name == "check_after_sales_eligibility" and isinstance(data, dict):
            fields = ("decision", "application_eligibility", "warranty_period_status")
            return {key: data[key] for key in fields if key in data}
        if tool_name in {"get_related_knowledge", "search_knowledge"} and isinstance(data, list):
            evidence = [item for item in data if isinstance(item, dict)]
            retrieval_methods = list(dict.fromkeys(
                item["retrieval_method"] for item in evidence
                if isinstance(item.get("retrieval_method"), str)
            ))
            return {
                "document_ids": list(dict.fromkeys(
                    item.get("document_id", item.get("id")) for item in evidence
                    if isinstance(item.get("document_id", item.get("id")), str)
                )),
                "chunk_ids": [item["chunk_id"] for item in evidence if isinstance(item.get("chunk_id"), str)],
                "evidence_ids": [item["evidence_id"] for item in evidence if isinstance(item.get("evidence_id"), str)],
                "retrieval_method": retrieval_methods[0] if len(retrieval_methods) == 1 else None,
                "retrieval_methods": retrieval_methods,
                "knowledge_types": list(dict.fromkeys(
                    item["knowledge_type"] for item in evidence
                    if isinstance(item.get("knowledge_type"), str)
                )),
                "evidence_scopes": [
                    {
                        "evidence_id": item["evidence_id"],
                        "scope": item["scope"],
                        "scope_key": item["scope_key"],
                    }
                    for item in evidence
                    if isinstance(item.get("evidence_id"), str)
                    and isinstance(item.get("scope"), str)
                    and isinstance(item.get("scope_key"), str)
                ],
            }
        if tool_name in {"list_user_orders", "get_order"}:
            orders = data if isinstance(data, list) else [data]
            return {
                "orders": [
                    {
                        "order_id": item.get("id"),
                        "order_status": item.get("status"),
                        "items": [
                            {
                                "order_item_id": child.get("id"),
                                "product_id": child.get("product_id"),
                                "product_name": (child.get("product") or {}).get("name"),
                                "product_model": (child.get("product") or {}).get("model"),
                                "product_knowledge_key": (child.get("product") or {}).get("knowledge_key"),
                                "warranty_provider": child.get("warranty_provider"),
                                "warranty_months": child.get("warranty_months"),
                                "store_key": child.get("store_key"),
                            }
                            for child in item.get("items", [])
                            if isinstance(child, dict)
                        ],
                    }
                    for item in orders if isinstance(item, dict)
                ]
            }
        if tool_name == "get_product" and isinstance(data, dict):
            fields = ("id", "knowledge_key", "model", "category")
            return {"product": {key: data[key] for key in fields if key in data}}
        if tool_name in {"list_after_sales_cases", "get_after_sales_case"}:
            cases = data if isinstance(data, list) else [data]
            fields = ("id", "order_item_id", "type", "status", "warranty_resolution")
            return {
                "cases": [
                    {key: item[key] for key in fields if key in item}
                    for item in cases if isinstance(item, dict)
                ]
            }
        if tool_name == "request_handoff" and isinstance(data, dict):
            fields = ("handoff_ticket_id", "handoff_status", "conversation_status", "system_message_id")
            return {key: data[key] for key in fields if key in data}
        return {"success": True}

    @staticmethod
    def _normalized_arguments(arguments: BaseModel) -> str:
        return json.dumps(arguments.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
