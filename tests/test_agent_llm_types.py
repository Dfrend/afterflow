import unittest

from pydantic import ValidationError

from app.agent.exceptions import InvalidLLMResponse, LLMError
from app.agent.llm.base import LLMClient
from app.agent.llm.fake import FakeLLMClient
from app.agent.types import AgentContext, LLMMessage, LLMResponse, LLMRole, ToolCall, ToolDefinition
from app.models import Message


class AgentLLMTypesTests(unittest.TestCase):
    def test_llm_message_is_not_database_message(self):
        message = LLMMessage(role=LLMRole.USER, content="hello")
        self.assertNotIsInstance(message, Message)
        self.assertIsNot(LLMMessage, Message)
        self.assertEqual(message.model_dump()["role"], "USER")
        self.assertEqual({role.value for role in LLMRole}, {"SYSTEM", "USER", "ASSISTANT", "TOOL"})
        tool_message = LLMMessage(role=LLMRole.TOOL, tool_call_id="call-1", tool_name="get_order", content="{}")
        self.assertEqual(tool_message.tool_call_id, "call-1")

    def test_response_has_exactly_one_result(self):
        final = LLMResponse(final_answer="Here is the answer")
        call = LLMResponse(tool_call=ToolCall(id="call-1", name="get_order", arguments={"order_id": 10}))
        self.assertEqual(final.final_answer, "Here is the answer")
        self.assertEqual(final.model_dump()["answer"], "Here is the answer")
        self.assertEqual(final.used_evidence_ids, [])
        self.assertIsNone(final.tool_call)
        self.assertEqual(call.tool_call.arguments, {"order_id": 10})
        self.assertIsNone(call.final_answer)
        with self.assertRaises(InvalidLLMResponse):
            LLMResponse()
        with self.assertRaises(InvalidLLMResponse):
            LLMResponse(final_answer="answer", tool_call=call.tool_call)
        with self.assertRaises(InvalidLLMResponse):
            LLMResponse(final_answer="  ")
        with self.assertRaises(ValidationError):
            final.tool_call = call.tool_call
        attributed = LLMResponse(answer="Supported", used_evidence_ids=["doc:chunk"])
        self.assertEqual(attributed.final_answer, "Supported")
        self.assertEqual(attributed.used_evidence_ids, ["doc:chunk"])
        with self.assertRaises(InvalidLLMResponse):
            LLMResponse(tool_call=call.tool_call, used_evidence_ids=["doc:chunk"])
        with self.assertRaises(ValidationError):
            LLMResponse(answer="Supported", used_evidence_ids=[123])

    def test_tool_definition_serializes_without_internal_metadata(self):
        tool = ToolDefinition(name="get_order", description="Read an order", input_schema={
            "type": "object", "properties": {"order_id": {"type": "integer"}}
        })
        self.assertEqual(ToolDefinition.model_validate_json(tool.model_dump_json()), tool)
        self.assertEqual(set(tool.model_dump()), {"name", "description", "input_schema"})
        with self.assertRaises(ValidationError):
            ToolDefinition(name="get_order", description="Read", input_schema={}, side_effect="READ_ONLY")

    def test_agent_context_contains_messages_and_tools(self):
        message = LLMMessage(role=LLMRole.SYSTEM, content="instructions")
        tool = ToolDefinition(name="get_order", description="Read", input_schema={"type": "object"})
        context = AgentContext(messages=[message], tools=[tool])
        self.assertEqual(context.messages, [message])
        self.assertEqual(context.tools, [tool])

    def test_fake_returns_script_and_records_snapshots(self):
        scripted = [
            LLMResponse(tool_call=ToolCall(id="call-1", name="get_order", arguments={"order_id": 10})),
            LLMResponse(final_answer="Order found"),
        ]
        client: LLMClient = FakeLLMClient(scripted)
        messages = [LLMMessage(role=LLMRole.USER, content="Find order")]
        tools = [ToolDefinition(name="get_order", description="Read", input_schema={"type": "object"})]
        self.assertEqual(client.generate(messages, tools).tool_call.name, "get_order")
        messages.append(LLMMessage(role=LLMRole.TOOL, tool_call_id="call-1", content="found"))
        self.assertEqual(client.generate(messages, tools).final_answer, "Order found")
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(len(client.calls[0].messages), 1)
        self.assertEqual(client.calls[0].tools, tools)
        self.assertEqual(len(client.calls[1].messages), 2)
        with self.assertRaisesRegex(LLMError, "exhausted"):
            client.generate(messages, tools)
        self.assertEqual(len(client.calls), 3)
