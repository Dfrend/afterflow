import json
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from pydantic import BaseModel, ConfigDict
from pydantic import SecretStr

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent.context import ContextBuilder
from app.agent.exceptions import AgentRuntimeError, LLMError
from app.agent.llm.deepseek import DeepSeekLLMClient
from app.agent.llm.fake import FakeLLMClient
from app.agent.runtime import AgentRuntime
from app.agent.tools import Tool, ToolContext, ToolRegistry, ToolResult, ToolSideEffect
from app.agent.tools.builtin.orders import GetOrderTool, ListUserOrdersTool
from app.agent.tools.builtin.handoff import RequestHandoffTool
from app.agent.types import LLMResponse, LLMRole, ToolCall
from app.core.config import Settings
from app.core.exceptions import BusinessRuleViolation, PermissionDenied, ResourceNotFound
from app.db.base import Base
from app.models import (
    AgentRunStatus, AgentStepStatus, AgentStepType, ConversationStatus, HandoffOrigin,
    MessageSenderType,
    OrderStatus, ProviderAttemptStatus, ProviderErrorType, RuntimeGuardType,
    ToolErrorClass, ToolExecutionStatus, ToolValidationStatus, User,
)
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.repositories.confirmations import ConfirmationRepository
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService
from app.services.handoff_workflows import HandoffWorkflowService
from app.services.confirmations import ConfirmationService
from app.services.agent_traces import AgentTraceService
from app.services.orders import OrderService
from app.models.enums import HandoffReason


def call(call_id, name, arguments):
    return LLMResponse(tool_call=ToolCall(id=call_id, name=name, arguments=arguments))


class AgentRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine, expire_on_commit=False)
        self.db = self.factory()
        self.db.add(User(name="Runtime user"))
        self.db.commit()
        conversations = ConversationRepository(self.db)
        self.conversations = ConversationService(conversations, MessageRepository(self.db))
        self.handoffs = HandoffService(HandoffRepository(self.db), conversations)
        self.conversation = self.conversations.create_conversation(1)
        self.user_message = self.conversations.add_user_message(self.conversation.id, 1, "我的订单呢？")
        self.registry = ToolRegistry()
        self.orders = Mock(spec=OrderService)
        self.registry.register(ListUserOrdersTool(self.orders))
        self.registry.register(GetOrderTool(self.orders))
        now = datetime(2026, 9, 24, tzinfo=timezone.utc)
        product = SimpleNamespace(id=3, name="Headset", brand="Brand", model="H1",
                                  category="Audio", warranty_months=12)
        item = SimpleNamespace(id=21, product_id=3, quantity=1, unit_price=Decimal("80.00"), product=product)
        self.order = SimpleNamespace(id=10, user_id=1, status=OrderStatus.DELIVERED,
                                     total_amount=Decimal("80.00"), created_at=now, paid_at=now,
                                     shipped_at=now, delivered_at=now, items=[item])
        self.orders.list_user_orders.return_value = [self.order]
        self.orders.get_user_order.return_value = self.order

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def runtime(self, script, *, max_steps=8, confirmations=None):
        llm = FakeLLMClient(script)
        runtime = AgentRuntime(
            self.conversations, ContextBuilder(self.conversations, self.registry), llm,
            self.registry, confirmations=confirmations, max_steps=max_steps,
            clock=lambda: datetime(2026, 9, 24, 12, tzinfo=timezone.utc),
        )
        return runtime, llm

    def run_turn(self, runtime):
        return runtime.process_turn(self.conversation.id, self.user_message.id)

    def test_direct_answer_persists_agent_message(self):
        runtime, llm = self.runtime([LLMResponse(
            final_answer="找到您的订单了。", provider_request_id="fake-req-1",
            response_model="fake-model", finish_reason="stop",
            input_tokens=17, output_tokens=8, total_tokens=25,
        )])
        result = self.run_turn(runtime)
        self.assertEqual((result.sender_type, result.content, result.sequence_no),
                         (MessageSenderType.AGENT, "找到您的订单了。", 2))
        self.assertEqual([m.sender_type for m in self.conversations.list_messages(self.conversation.id, 1)],
                         [MessageSenderType.USER, MessageSenderType.AGENT])
        self.assertEqual(len(llm.calls), 1)
        self.orders.list_user_orders.assert_not_called()
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual((trace.status, trace.step_count, trace.provider),
                         (AgentRunStatus.COMPLETED, 1, "fake"))
        self.assertEqual(trace.steps[0].response_type, AgentStepType.FINAL_ANSWER)
        self.assertEqual(trace.provider_attempt_count, 1)
        self.assertEqual((trace.provider_attempts[0].attempt_no, trace.provider_attempts[0].status),
                         (1, ProviderAttemptStatus.SUCCEEDED))
        self.assertEqual((trace.provider_attempts[0].provider_request_id,
                          trace.provider_attempts[0].response_model,
                          trace.provider_attempts[0].finish_reason,
                          trace.provider_attempts[0].input_tokens,
                          trace.provider_attempts[0].output_tokens,
                          trace.provider_attempts[0].total_tokens),
                         ("fake-req-1", "fake-model", "stop", 17, 8, 25))
        self.assertEqual(trace.steps[0].status, AgentStepStatus.COMPLETED)
        self.assertEqual(trace.steps[0].output_message_id, result.id)
        self.assertIsNotNone(trace.finished_at)
        self.assertGreaterEqual(trace.duration_ms, 0)
        self.assertEqual(runtime.traces.list_for_conversation(self.conversation.id)[0].id, trace.id)

    def test_one_tool_call_result_is_turn_only(self):
        runtime, llm = self.runtime([
            call("c1", "list_user_orders", {}), LLMResponse(final_answer="您有一笔订单。"),
        ])
        result = self.run_turn(runtime)
        self.assertEqual(result.content, "您有一笔订单。")
        self.orders.list_user_orders.assert_called_once_with(1)
        second_messages = llm.calls[1].messages
        self.assertEqual([m.role for m in second_messages[-2:]], [LLMRole.ASSISTANT, LLMRole.TOOL])
        self.assertEqual(second_messages[-1].tool_call_id, "c1")
        self.assertTrue(json.loads(second_messages[-1].content)["success"])
        self.assertEqual(len(self.conversations.list_messages(self.conversation.id, 1)), 2)
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual((trace.tool_validation_count, trace.tool_execution_count,
                          trace.tool_retry_count), (1, 1, 0))
        self.assertEqual((trace.tool_observations[0].validation_status,
                          trace.tool_observations[0].was_executed,
                          trace.tool_observations[0].execution_status,
                          trace.tool_observations[0].execution_attempt_count,
                          trace.tool_observations[0].retry_count),
                         (ToolValidationStatus.VALID, True, ToolExecutionStatus.SUCCEEDED, 1, 0))

    def test_two_tools_execute_in_order(self):
        runtime, llm = self.runtime([
            call("c1", "list_user_orders", {}),
            call("c2", "get_order", {"order_id": 10}),
            LLMResponse(final_answer="订单已签收。"),
        ])
        self.run_turn(runtime)
        self.orders.list_user_orders.assert_called_once_with(1)
        self.orders.get_user_order.assert_called_once_with(10, 1)
        self.assertEqual([m.tool_name for m in llm.calls[2].messages if m.role == LLMRole.TOOL],
                         ["list_user_orders", "get_order"])
        trace = runtime.traces.get_run(runtime.traces.get_by_trigger_message(self.user_message.id).id)
        self.assertEqual(trace.step_count, 3)
        self.assertEqual((trace.tool_validation_count, trace.tool_execution_count,
                          trace.tool_retry_count), (2, 2, 0))
        self.assertTrue(all(item.validation_status == ToolValidationStatus.VALID
                            and item.was_executed
                            and item.execution_status == ToolExecutionStatus.SUCCEEDED
                            and item.execution_attempt_count == 1
                            and item.retry_count == 0
                            for item in trace.tool_observations))
        self.assertEqual([step.step_no for step in trace.steps], [1, 2, 3])
        self.assertEqual([step.response_type for step in trace.steps], [
            AgentStepType.TOOL_CALL, AgentStepType.TOOL_CALL, AgentStepType.FINAL_ANSWER,
        ])

    def test_unknown_tool_and_invalid_arguments_can_be_corrected(self):
        runtime, llm = self.runtime([
            call("c1", "missing_tool", {}),
            call("c2", "get_order", {"order_id": -1}),
            call("c3", "get_order", {"order_id": 10}),
            LLMResponse(final_answer="订单信息已找到。"),
        ])
        self.run_turn(runtime)
        self.assertEqual(self.orders.get_user_order.call_count, 1)
        self.assertEqual(json.loads(llm.calls[1].messages[-1].content)["error"]["code"], "UNKNOWN_TOOL")
        self.assertEqual(json.loads(llm.calls[2].messages[-1].content)["error"]["code"], "TOOL_ARGUMENTS_INVALID")
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual((trace.status, trace.tool_validation_count, trace.tool_execution_count,
                          trace.guard_trigger_count),
                         (AgentRunStatus.COMPLETED, 3, 1, 2))
        self.assertEqual([item.validation_status for item in trace.tool_observations], [
            ToolValidationStatus.UNKNOWN_TOOL, ToolValidationStatus.INVALID_ARGUMENTS,
            ToolValidationStatus.VALID,
        ])
        self.assertEqual([item.error_class for item in trace.tool_observations], [
            ToolErrorClass.TOOL_VALIDATION_ERROR, ToolErrorClass.TOOL_VALIDATION_ERROR, None,
        ])
        self.assertEqual([item.validation_error_code for item in trace.tool_observations], [
            "UNKNOWN_TOOL", "TOOL_ARGUMENTS_INVALID", None,
        ])
        self.assertEqual([event.guard_type for event in trace.guard_events], [
            RuntimeGuardType.UNKNOWN_TOOL, RuntimeGuardType.INVALID_TOOL_ARGUMENTS,
        ])
        self.assertFalse(trace.tool_observations[0].was_executed)
        self.assertFalse(trace.tool_observations[1].was_executed)
        self.assertTrue(trace.tool_observations[2].was_executed)

    def test_business_failure_is_not_retried(self):
        self.orders.get_user_order.side_effect = ResourceNotFound("订单不存在", code="ORDER_NOT_FOUND")
        runtime, llm = self.runtime([
            call("c1", "get_order", {"order_id": 10}), LLMResponse(final_answer="没有找到该订单。"),
        ])
        self.run_turn(runtime)
        self.orders.get_user_order.assert_called_once()
        self.assertEqual(json.loads(llm.calls[1].messages[-1].content)["error"]["code"], "ORDER_NOT_FOUND")
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        observation = trace.tool_observations[0]
        self.assertEqual((observation.validation_status, observation.was_executed,
                          observation.execution_status, observation.error_class,
                          observation.error_code, observation.execution_attempt_count,
                          observation.retry_count),
                         (ToolValidationStatus.VALID, True, ToolExecutionStatus.BUSINESS_ERROR,
                          ToolErrorClass.TOOL_BUSINESS_ERROR, "ORDER_NOT_FOUND", 1, 0))
        self.assertEqual(trace.tool_execution_count, 1)

    def test_permission_and_rule_failures_are_explained_without_retry(self):
        for error in (
            PermissionDenied("无权访问订单", code="ORDER_ACCESS_DENIED"),
            BusinessRuleViolation("当前不允许", code="ORDER_STATE_INVALID"),
        ):
            with self.subTest(code=error.code):
                self.orders.get_user_order.reset_mock()
                self.orders.get_user_order.side_effect = error
                runtime, llm = self.runtime([
                    call("c1", "get_order", {"order_id": 10}),
                    LLMResponse(final_answer="无法获取该订单，请核对信息。"),
                ])
                self.assertEqual(self.run_turn(runtime).sender_type, MessageSenderType.AGENT)
                self.orders.get_user_order.assert_called_once_with(10, 1)
                self.assertEqual(json.loads(llm.calls[1].messages[-1].content)["error"]["code"], error.code)
                self.user_message = self.conversations.add_user_message(self.conversation.id, 1, "再查一次")

    def test_multiple_provider_tool_calls_are_rejected_and_not_executed(self):
        def sdk_call(call_id):
            return SimpleNamespace(id=call_id, type="function", function=SimpleNamespace(
                name="list_user_orders", arguments="{}",
            ))

        response = SimpleNamespace(choices=[SimpleNamespace(
            finish_reason="tool_calls",
            message=SimpleNamespace(content=None, tool_calls=[sdk_call("c1"), sdk_call("c2")]),
        )])
        sdk = Mock()
        sdk.chat.completions.create.return_value = response
        llm = DeepSeekLLMClient(
            Settings(postgres_password="test", deepseek_api_key=SecretStr("test-key")), client=sdk,
        )
        runtime = AgentRuntime(self.conversations, ContextBuilder(self.conversations, self.registry), llm, self.registry)
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "LLM_FAILED")
        self.assertEqual(sdk.chat.completions.create.call_count, 2)
        self.orders.list_user_orders.assert_not_called()
        self.assertEqual([message.sender_type for message in self.conversations.list_messages(self.conversation.id, 1)],
                         [MessageSenderType.USER])
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual((trace.provider, trace.model, trace.failure_step_no),
                         ("deepseek", "deepseek-flash", 1))
        self.assertEqual((trace.steps[0].status, trace.steps[0].response_type),
                         (AgentStepStatus.FAILED, AgentStepType.FAILED))
        self.assertEqual((trace.provider_attempt_count, trace.final_error_type,
                          trace.guard_trigger_count), (2, "INVALID_LLM_RESPONSE", 2))
        self.assertTrue(all(attempt.status == ProviderAttemptStatus.FAILED
                            and attempt.error_type == ProviderErrorType.INVALID_LLM_RESPONSE
                            for attempt in trace.provider_attempts))
        self.assertTrue(all(event.guard_type == RuntimeGuardType.MULTI_TOOL_RESPONSE
                            for event in trace.guard_events))

    def test_multi_tool_guard_recovers_on_provider_retry(self):
        def sdk_call(call_id):
            return SimpleNamespace(id=call_id, type="function", function=SimpleNamespace(
                name="list_user_orders", arguments="{}",
            ))

        rejected = SimpleNamespace(
            id="request-rejected", model="deepseek-test",
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=3, total_tokens=14),
            choices=[SimpleNamespace(
                finish_reason="tool_calls",
                message=SimpleNamespace(content=None, tool_calls=[sdk_call("c1"), sdk_call("c2")]),
            )],
        )
        accepted = SimpleNamespace(
            id="request-accepted", model="deepseek-test",
            usage=SimpleNamespace(prompt_tokens=13, completion_tokens=4, total_tokens=17),
            choices=[SimpleNamespace(
                finish_reason="stop", message=SimpleNamespace(content="已恢复正常回答。", tool_calls=[]),
            )],
        )
        sdk = Mock()
        sdk.chat.completions.create.side_effect = [rejected, accepted]
        settings = Settings(postgres_password="test", deepseek_api_key=SecretStr("test-key"))
        llm = DeepSeekLLMClient(settings, client=sdk)
        runtime = AgentRuntime(
            self.conversations, ContextBuilder(self.conversations, self.registry), llm, self.registry,
        )
        message = self.run_turn(runtime)
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual(message.content, "已恢复正常回答。")
        self.assertEqual((trace.status, trace.final_error_code, trace.guard_trigger_count),
                         (AgentRunStatus.COMPLETED, None, 1))
        self.assertEqual([attempt.status for attempt in trace.provider_attempts], [
            ProviderAttemptStatus.FAILED, ProviderAttemptStatus.SUCCEEDED,
        ])
        self.assertEqual(trace.guard_events[0].guard_type, RuntimeGuardType.MULTI_TOOL_RESPONSE)
        rejected_attempt, accepted_attempt = trace.provider_attempts
        self.assertEqual((rejected_attempt.error_type, rejected_attempt.finish_reason,
                          rejected_attempt.provider_request_id, rejected_attempt.response_model,
                          rejected_attempt.input_tokens, rejected_attempt.output_tokens,
                          rejected_attempt.total_tokens),
                         (ProviderErrorType.INVALID_LLM_RESPONSE, "tool_calls", "request-rejected",
                          "deepseek-test", 11, 3, 14))
        self.assertEqual((accepted_attempt.provider_request_id, accepted_attempt.response_model,
                          accepted_attempt.finish_reason, accepted_attempt.input_tokens,
                          accepted_attempt.output_tokens, accepted_attempt.total_tokens),
                         ("request-accepted", "deepseek-test", "stop", 13, 4, 17))

    def test_llm_error_retries_once(self):
        runtime, llm = self.runtime([LLMError("temporary"), LLMResponse(final_answer="已恢复。")])
        self.assertEqual(self.run_turn(runtime).content, "已恢复。")
        self.assertEqual(len(llm.calls), 2)
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual(trace.step_count, 1)
        self.assertEqual(len(trace.steps), 1)
        self.assertEqual(trace.steps[0].response_type, AgentStepType.FINAL_ANSWER)
        self.assertEqual(trace.status, AgentRunStatus.COMPLETED)
        self.assertEqual([attempt.status for attempt in trace.provider_attempts], [
            ProviderAttemptStatus.FAILED, ProviderAttemptStatus.SUCCEEDED,
        ])
        self.assertEqual((trace.provider_attempt_count, trace.step_count), (2, 1))
        self.user_message = self.conversations.add_user_message(self.conversation.id, 1, "再问一次")
        runtime, llm = self.runtime([LLMError("one"), LLMError("two")])
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "LLM_FAILED")
        self.assertEqual(len(llm.calls), 2)
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual((trace.status, trace.step_count, trace.final_error_code),
                         (AgentRunStatus.FAILED, 1, "LLM_FAILED"))
        self.assertEqual((trace.steps[0].status, trace.steps[0].response_type,
                          trace.steps[0].failure_reason),
                         (AgentStepStatus.FAILED, AgentStepType.FAILED, "LLM_FAILED"))
        self.assertEqual((trace.provider_attempt_count, trace.step_count,
                          trace.final_error_type), (2, 1, "PROVIDER_ERROR"))
        self.assertEqual([attempt.status for attempt in trace.provider_attempts], [
            ProviderAttemptStatus.FAILED, ProviderAttemptStatus.FAILED,
        ])
        self.assertEqual(len(self.conversations.list_messages(self.conversation.id, 1)), 3)

    def test_read_only_tool_technical_error_retries_once(self):
        self.orders.get_user_order.side_effect = [RuntimeError("temporary"), self.order]
        runtime, _ = self.runtime([
            call("c1", "get_order", {"order_id": 10}), LLMResponse(final_answer="已找到。"),
        ])
        self.run_turn(runtime)
        self.assertEqual(self.orders.get_user_order.call_count, 2)
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        observation = trace.tool_observations[0]
        self.assertEqual((trace.tool_validation_count, trace.tool_execution_count,
                          trace.tool_retry_count), (1, 1, 1))
        self.assertEqual((observation.execution_status, observation.error_class,
                          observation.execution_attempt_count, observation.retry_count),
                         (ToolExecutionStatus.SUCCEEDED, ToolErrorClass.TOOL_TECHNICAL_ERROR, 2, 1))
        self.assertIsNotNone(observation.execution_latency_ms)

    def test_read_only_tool_failure_stops_safely(self):
        self.orders.get_user_order.side_effect = RuntimeError("unavailable")
        runtime, _ = self.runtime([call("c1", "get_order", {"order_id": 10})])
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "READ_ONLY_TOOL_FAILED")
        self.assertEqual(self.orders.get_user_order.call_count, 2)
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        observation = trace.tool_observations[0]
        self.assertEqual((trace.tool_execution_count, trace.tool_retry_count,
                          trace.final_error_type), (1, 1, "TOOL_TECHNICAL_ERROR"))
        self.assertEqual((observation.execution_status, observation.error_class,
                          observation.error_code, observation.execution_attempt_count,
                          observation.retry_count),
                         (ToolExecutionStatus.TECHNICAL_ERROR, ToolErrorClass.TOOL_TECHNICAL_ERROR,
                          "READ_ONLY_TOOL_FAILED", 2, 1))
        self.assertEqual(len(self.conversations.list_messages(self.conversation.id, 1)), 1)

    def test_max_steps_and_consecutive_repetition(self):
        runtime, _ = self.runtime([
            call("c1", "list_user_orders", {}), call("c2", "get_order", {"order_id": 10}),
        ], max_steps=2)
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "AGENT_MAX_STEPS")
        self.orders.get_user_order.assert_not_called()
        first_trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual((first_trace.status, first_trace.final_error_code,
                          first_trace.failure_step_no, first_trace.final_error_type),
                         (AgentRunStatus.FAILED, "AGENT_MAX_STEPS", 2, "RUNTIME_MAX_STEPS"))
        self.assertEqual((first_trace.tool_validation_count, first_trace.tool_execution_count,
                          first_trace.guard_trigger_count), (1, 1, 1))
        self.assertEqual(first_trace.guard_events[0].guard_type, RuntimeGuardType.MAX_STEPS)
        self.assertEqual(first_trace.steps[1].status, AgentStepStatus.COMPLETED)
        self.user_message = self.conversations.add_user_message(self.conversation.id, 1, "繼續查詢")

        self.orders.reset_mock()
        self.orders.list_user_orders.return_value = [self.order]
        runtime, _ = self.runtime([
            call("c1", "list_user_orders", {}), call("c2", "list_user_orders", {}),
        ])
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "AGENT_REPEATED_TOOL_CALL")
        self.orders.list_user_orders.assert_called_once()
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual((trace.status, trace.step_count, trace.final_error_code,
                          trace.failure_step_no, trace.final_error_type),
                         (AgentRunStatus.FAILED, 2, "AGENT_REPEATED_TOOL_CALL", 2,
                          "RUNTIME_REPEATED_TOOL"))
        self.assertEqual((trace.tool_validation_count, trace.tool_execution_count,
                          trace.guard_trigger_count), (2, 1, 1))
        self.assertEqual(trace.guard_events[0].guard_type, RuntimeGuardType.REPEATED_TOOL_CALL)
        self.assertEqual([observation.was_executed for observation in trace.tool_observations],
                         [True, False])
        self.assertEqual(trace.steps[0].status, AgentStepStatus.COMPLETED)
        self.assertEqual((trace.steps[1].status, trace.steps[1].response_type),
                         (AgentStepStatus.COMPLETED, AgentStepType.TOOL_CALL))
        self.assertEqual(len(self.conversations.list_messages(self.conversation.id, 1)), 2)

    def test_repetition_normalizes_argument_key_order(self):
        class PairArguments(BaseModel):
            model_config = ConfigDict(extra="forbid")
            first: int
            second: int

        class PairTool(Tool):
            name = "pair_test"
            description = "Read a pair"
            input_model = PairArguments
            side_effect = ToolSideEffect.READ_ONLY

            def __init__(inner):
                inner.calls = 0

            def execute(inner, context: ToolContext, arguments: PairArguments) -> ToolResult:
                inner.calls += 1
                return ToolResult.ok({"sum": arguments.first + arguments.second})

        tool = PairTool()
        self.registry.register(tool)
        runtime, _ = self.runtime([
            call("c1", "pair_test", {"first": 1, "second": 2}),
            call("c2", "pair_test", {"second": 2, "first": 1}),
        ])
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "AGENT_REPEATED_TOOL_CALL")
        self.assertEqual(tool.calls, 1)

    def test_non_agent_active_conversation_does_not_call_llm(self):
        self.conversations.close_conversation(self.conversation.id, 1)
        runtime, llm = self.runtime([LLMResponse(final_answer="should not appear")])
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "CONVERSATION_NOT_AGENT_ACTIVE")
        self.assertEqual(llm.calls, [])

    def test_start_refreshes_stale_conversation_state(self):
        with self.factory() as other_db:
            other_service = ConversationService(ConversationRepository(other_db), MessageRepository(other_db))
            other_service.close_conversation(self.conversation.id, 1)
        # The original Session still has the formerly active instance cached.
        runtime, llm = self.runtime([LLMResponse(final_answer="should not appear")])
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "CONVERSATION_NOT_AGENT_ACTIVE")
        self.assertEqual(llm.calls, [])

    def test_confirmation_proposal_trace_links_request_and_summary(self):
        class ProposalArguments(BaseModel):
            model_config = ConfigDict(extra="forbid")
            value: str

        class ProposalTool(Tool):
            name = "proposal_test"
            description = "Create a confirmed proposal"
            input_model = ProposalArguments
            side_effect = ToolSideEffect.WRITE
            requires_confirmation = True

            def execute(inner, context: ToolContext, arguments: ProposalArguments) -> ToolResult:
                return ToolResult.ok({})

            def confirmation_summary(inner, context: ToolContext, arguments: ProposalArguments) -> str:
                return f"Confirm {arguments.value}?"

        self.registry.register(ProposalTool())
        confirmations = ConfirmationService(
            ConfirmationRepository(self.db), ConversationRepository(self.db), self.registry,
        )
        runtime, _ = self.runtime([
            call("c1", "proposal_test", {"value": "repair"}),
        ], confirmations=confirmations)
        result = self.run_turn(runtime)
        self.assertEqual(result.confirmation.status.value, "PENDING")
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual(trace.status, AgentRunStatus.WAITING_CONFIRMATION)
        self.assertEqual(trace.steps[0].response_type, AgentStepType.TOOL_CALL)
        self.assertEqual(trace.steps[0].confirmation_request_id, result.confirmation.id)
        self.assertEqual(trace.steps[0].output_message_id, result.message.id)

    def test_terminal_handoff_trace_links_ticket_and_system_notice(self):
        workflow = HandoffWorkflowService(
            self.handoffs, self.conversations, ConfirmationRepository(self.db),
        )
        self.registry.register(RequestHandoffTool(workflow))
        runtime, _ = self.runtime([
            call("c1", "request_handoff", {
                "reason": "USER_REQUEST", "summary": "User asks for a person",
            }),
        ])
        message = self.run_turn(runtime)
        trace = runtime.traces.get_by_trigger_message(self.user_message.id)
        self.assertEqual(trace.status, AgentRunStatus.HANDED_OFF)
        self.assertEqual(trace.steps[0].response_type, AgentStepType.TOOL_CALL)
        self.assertEqual(trace.steps[0].output_message_id, message.id)
        self.assertIsNotNone(trace.steps[0].handoff_ticket_id)
        with self.factory() as db:
            from app.models import HandoffTicket
            ticket = db.get(HandoffTicket, trace.steps[0].handoff_ticket_id)
            self.assertEqual(ticket.origin, HandoffOrigin.AGENT_CONTROL)
            self.assertEqual((ticket.source_agent_run_id, ticket.source_agent_step_no,
                              ticket.system_message_id),
                             (trace.id, 1, message.id))
        self.assertEqual(runtime.traces.get_by_handoff(trace.steps[0].handoff_ticket_id).id, trace.id)

    def test_trace_write_failure_does_not_change_final_answer(self):
        def unavailable_session():
            raise RuntimeError("trace database unavailable")

        runtime, _ = self.runtime([LLMResponse(final_answer="回复已准备好。")])
        runtime.traces = AgentTraceService(unavailable_session)
        result = self.run_turn(runtime)
        self.assertEqual((result.sender_type, result.content),
                         (MessageSenderType.AGENT, "回复已准备好。"))
        self.assertEqual(len(self.conversations.list_messages(self.conversation.id, 1)), 2)

    def test_write_and_control_tools_are_not_exposed_or_executed(self):
        class EmptyArguments(BaseModel):
            model_config = ConfigDict(extra="forbid")

        class UnsafeTool(Tool):
            description = "Unsafe action"
            input_model = EmptyArguments

            def __init__(inner, name, side_effect):
                inner.name = name
                inner.side_effect = side_effect
                inner.executed = False

            def execute(inner, context: ToolContext, arguments: EmptyArguments) -> ToolResult:
                inner.executed = True
                return ToolResult.ok({})

        for name, side_effect in (("write_test", ToolSideEffect.WRITE),
                                  ("control_test", ToolSideEffect.CONTROL)):
            tool = UnsafeTool(name, side_effect)
            self.registry.register(tool)
            runtime, llm = self.runtime([call("c1", name, {})])
            with self.assertRaises(AgentRuntimeError) as raised:
                self.run_turn(runtime)
            self.assertEqual(raised.exception.code, "TOOL_NOT_READ_ONLY")
            self.assertFalse(tool.executed)
            self.assertNotIn(name, {definition.name for definition in llm.calls[0].tools})

    def test_read_transaction_is_released_before_each_llm_call(self):
        class TransactionCheckingLLM(FakeLLMClient):
            def __init__(inner, script, db):
                super().__init__(script)
                inner.db = db

            def generate(inner, messages, tools):
                self.assertFalse(inner.db.in_transaction())
                return super().generate(messages, tools)

        llm = TransactionCheckingLLM([
            call("c1", "list_user_orders", {}), LLMResponse(final_answer="完成"),
        ], self.db)
        runtime = AgentRuntime(self.conversations, ContextBuilder(self.conversations, self.registry),
                               llm, self.registry)
        self.run_turn(runtime)
        self.assertEqual(len(llm.calls), 2)

    def test_state_change_during_llm_prevents_agent_message(self):
        class SwitchingLLM(FakeLLMClient):
            def __init__(inner, responses, transition):
                super().__init__(responses)
                inner.transition = transition

            def generate(inner, messages, tools):
                inner.transition()
                return super().generate(messages, tools)

        switched = False

        def transition():
            nonlocal switched
            if not switched:
                self.handoffs.request_handoff(self.conversation.id, HandoffReason.USER_REQUEST, "Need a human")
                switched = True

        llm = SwitchingLLM([LLMResponse(final_answer="late answer")], transition)
        runtime = AgentRuntime(self.conversations, ContextBuilder(self.conversations, self.registry),
                               llm, self.registry)
        with self.assertRaises(BusinessRuleViolation):
            self.run_turn(runtime)
        self.assertEqual(self.conversation.status, ConversationStatus.HANDOFF_PENDING)
        self.assertEqual(len(self.conversations.list_messages(self.conversation.id, 1)), 1)
