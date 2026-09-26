import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from pydantic import BaseModel, ConfigDict

from app.agent.context import ContextBuilder
from app.agent.tools import Tool, ToolContext, ToolRegistry, ToolResult, ToolSideEffect
from app.agent.types import AgentContext, LLMMessage, LLMRole
from app.models import Conversation, ConversationStatus, Message, MessageSenderType
from app.services.conversations import ConversationService


class EmptyArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TestDefinitionTool(Tool):
    name = "test_lookup"
    description = "A test-only read tool"
    input_model = EmptyArguments
    side_effect = ToolSideEffect.READ_ONLY

    def execute(self, context: ToolContext, arguments: EmptyArguments) -> ToolResult:
        raise AssertionError("ContextBuilder must not execute tools")


class ContextBuilderTests(unittest.TestCase):
    def setUp(self):
        self.service = Mock(spec=ConversationService)
        self.registry = ToolRegistry()
        self.registry.register(TestDefinitionTool())
        self.builder = ContextBuilder(self.service, self.registry)
        self.conversation = Conversation(id=10, user_id=7, status=ConversationStatus.AGENT_ACTIVE)
        self.current_time = datetime(2026, 9, 24, 15, 30, tzinfo=timezone(timedelta(hours=8)))

    def _message(self, sequence, sender, content):
        return Message(conversation_id=10, sequence_no=sequence, sender_type=sender, content=content)

    def test_maps_full_history_without_elevating_system_notice(self):
        self.service.list_messages.return_value = [
            self._message(4, MessageSenderType.HUMAN, "人工答复"),
            self._message(2, MessageSenderType.AGENT, "助手答复"),
            self._message(3, MessageSenderType.SYSTEM, "已转人工"),
            self._message(1, MessageSenderType.USER, "我的耳机坏了"),
        ]
        context = self.builder.build(self.conversation, current_time=self.current_time)
        self.service.list_messages.assert_called_once_with(10, 7)
        self.assertEqual([message.role for message in context.messages], [
            LLMRole.SYSTEM, LLMRole.SYSTEM, LLMRole.USER, LLMRole.ASSISTANT,
            LLMRole.ASSISTANT, LLMRole.ASSISTANT,
        ])
        self.assertEqual([message.content for message in context.messages[2:]], [
            "我的耳机坏了", "助手答复", "[系统通知] 已转人工", "[人工客服] 人工答复",
        ])
        self.assertTrue(all(message.role != LLMRole.SYSTEM for message in context.messages[2:]))

    def test_prompt_time_and_tool_definitions(self):
        self.service.list_messages.return_value = []
        context = self.builder.build(self.conversation, current_time=self.current_time)
        prompt, time_message = context.messages
        self.assertIn("通过 Tool 获取", prompt.content)
        self.assertIn("由现有 Service 完成", prompt.content)
        self.assertIn("先补问", prompt.content)
        self.assertIn("Confirmation", prompt.content)
        self.assertNotIn("七天", prompt.content)
        self.assertEqual(time_message.content, "当前时间：2026-09-24T15:30:00+08:00")
        self.assertNotIn("user_id", prompt.content + time_message.content)
        self.assertNotIn("conversation_id", prompt.content + time_message.content)
        self.assertEqual(context.tools, self.registry.list_definitions())
        self.assertEqual(set(context.tools[0].model_dump()), {"name", "description", "input_schema"})

    def test_context_contains_runtime_types_only_and_does_not_load_business_data(self):
        self.service.list_messages.return_value = [self._message(1, MessageSenderType.USER, "hello")]
        with unittest.mock.patch.object(self.registry, "execute", side_effect=AssertionError("tool executed")):
            context = self.builder.build(self.conversation, current_time=self.current_time)
        self.assertIsInstance(context, AgentContext)
        self.assertTrue(all(isinstance(message, LLMMessage) for message in context.messages))
        self.assertFalse(any(isinstance(message, Message) for message in context.messages))
        self.assertFalse(any(isinstance(value, (Conversation, Message)) for value in context.model_dump().values()))
        self.service.assert_has_calls([unittest.mock.call.list_messages(10, 7)])
        self.assertEqual(self.service.method_calls, [unittest.mock.call.list_messages(10, 7)])

    def test_requires_timezone_aware_current_time(self):
        with self.assertRaisesRegex(ValueError, "timezone"):
            self.builder.build(self.conversation, current_time=datetime(2026, 9, 24))
        self.service.list_messages.assert_not_called()
