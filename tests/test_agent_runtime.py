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
from app.agent.types import LLMResponse, LLMRole, ToolCall
from app.core.config import Settings
from app.core.exceptions import BusinessRuleViolation, PermissionDenied, ResourceNotFound
from app.db.base import Base
from app.models import ConversationStatus, MessageSenderType, OrderStatus, User
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService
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

    def runtime(self, script, *, max_steps=8):
        llm = FakeLLMClient(script)
        runtime = AgentRuntime(
            self.conversations, ContextBuilder(self.conversations, self.registry), llm,
            self.registry, max_steps=max_steps,
            clock=lambda: datetime(2026, 9, 24, 12, tzinfo=timezone.utc),
        )
        return runtime, llm

    def run_turn(self, runtime):
        return runtime.process_turn(self.conversation.id, self.user_message.id)

    def test_direct_answer_persists_agent_message(self):
        runtime, llm = self.runtime([LLMResponse(final_answer="找到您的订单了。")])
        result = self.run_turn(runtime)
        self.assertEqual((result.sender_type, result.content, result.sequence_no),
                         (MessageSenderType.AGENT, "找到您的订单了。", 2))
        self.assertEqual([m.sender_type for m in self.conversations.list_messages(self.conversation.id, 1)],
                         [MessageSenderType.USER, MessageSenderType.AGENT])
        self.assertEqual(len(llm.calls), 1)
        self.orders.list_user_orders.assert_not_called()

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

    def test_business_failure_is_not_retried(self):
        self.orders.get_user_order.side_effect = ResourceNotFound("订单不存在", code="ORDER_NOT_FOUND")
        runtime, llm = self.runtime([
            call("c1", "get_order", {"order_id": 10}), LLMResponse(final_answer="没有找到该订单。"),
        ])
        self.run_turn(runtime)
        self.orders.get_user_order.assert_called_once()
        self.assertEqual(json.loads(llm.calls[1].messages[-1].content)["error"]["code"], "ORDER_NOT_FOUND")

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

    def test_llm_error_retries_once(self):
        runtime, llm = self.runtime([LLMError("temporary"), LLMResponse(final_answer="已恢复。")])
        self.assertEqual(self.run_turn(runtime).content, "已恢复。")
        self.assertEqual(len(llm.calls), 2)
        self.user_message = self.conversations.add_user_message(self.conversation.id, 1, "再问一次")
        runtime, llm = self.runtime([LLMError("one"), LLMError("two")])
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "LLM_FAILED")
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(len(self.conversations.list_messages(self.conversation.id, 1)), 3)

    def test_read_only_tool_technical_error_retries_once(self):
        self.orders.get_user_order.side_effect = [RuntimeError("temporary"), self.order]
        runtime, _ = self.runtime([
            call("c1", "get_order", {"order_id": 10}), LLMResponse(final_answer="已找到。"),
        ])
        self.run_turn(runtime)
        self.assertEqual(self.orders.get_user_order.call_count, 2)

    def test_read_only_tool_failure_stops_safely(self):
        self.orders.get_user_order.side_effect = RuntimeError("unavailable")
        runtime, _ = self.runtime([call("c1", "get_order", {"order_id": 10})])
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "READ_ONLY_TOOL_FAILED")
        self.assertEqual(self.orders.get_user_order.call_count, 2)
        self.assertEqual(len(self.conversations.list_messages(self.conversation.id, 1)), 1)

    def test_max_steps_and_consecutive_repetition(self):
        runtime, _ = self.runtime([
            call("c1", "list_user_orders", {}), call("c2", "get_order", {"order_id": 10}),
        ], max_steps=2)
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "AGENT_MAX_STEPS")
        self.orders.get_user_order.assert_not_called()

        self.orders.reset_mock()
        self.orders.list_user_orders.return_value = [self.order]
        runtime, _ = self.runtime([
            call("c1", "list_user_orders", {}), call("c2", "list_user_orders", {}),
        ])
        with self.assertRaises(AgentRuntimeError) as raised:
            self.run_turn(runtime)
        self.assertEqual(raised.exception.code, "AGENT_REPEATED_TOOL_CALL")
        self.orders.list_user_orders.assert_called_once()
        self.assertEqual(len(self.conversations.list_messages(self.conversation.id, 1)), 1)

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
