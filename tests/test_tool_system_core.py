import unittest

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agent.tools import Tool, ToolContext, ToolRegistry, ToolResult, ToolSideEffect, UnknownToolError
from app.core.exceptions import ResourceNotFound


class LookupArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: int = Field(gt=0)


class LookupTool(Tool):
    name = "lookup_test_order"
    description = "Look up a test order"
    input_model = LookupArguments
    side_effect = ToolSideEffect.READ_ONLY

    def __init__(self):
        self.calls = []

    def execute(self, context: ToolContext, arguments: LookupArguments) -> ToolResult:
        self.calls.append((context, arguments))
        return ToolResult.ok({"order_id": arguments.order_id, "owner_id": context.user_id})


class MissingTool(LookupTool):
    name = "missing_test_order"

    def execute(self, context: ToolContext, arguments: LookupArguments) -> ToolResult:
        raise ResourceNotFound("订单不存在", code="ORDER_NOT_FOUND")


class BrokenTool(LookupTool):
    name = "broken_test_order"

    def execute(self, context: ToolContext, arguments: LookupArguments) -> ToolResult:
        raise RuntimeError("database is down")


class ToolSystemCoreTests(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry()
        self.tool = LookupTool()
        self.registry.register(self.tool)
        self.context = ToolContext(user_id=7, conversation_id=11)

    def test_register_get_and_duplicate(self):
        self.assertIs(self.registry.get("lookup_test_order"), self.tool)
        self.assertEqual(self.tool.side_effect, ToolSideEffect.READ_ONLY)
        self.assertFalse(self.tool.requires_confirmation)
        self.assertFalse(self.tool.terminal_on_success)
        self.assertEqual({member.value for member in ToolSideEffect}, {"READ_ONLY", "WRITE", "CONTROL"})
        with self.assertRaisesRegex(ValueError, "already registered"):
            self.registry.register(LookupTool())

    def test_definition_exposes_only_llm_fields(self):
        definition = self.registry.list_definitions()[0]
        self.assertEqual(set(definition.model_dump()), {"name", "description", "input_schema"})
        self.assertEqual(definition.name, self.tool.name)
        self.assertIn("order_id", definition.input_schema["properties"])
        self.assertEqual(definition.input_schema["additionalProperties"], False)

    def test_arguments_are_validated_and_context_is_separate(self):
        arguments = self.registry.validate_arguments("lookup_test_order", {"order_id": 3})
        self.assertIsInstance(arguments, LookupArguments)
        self.assertEqual(arguments.order_id, 3)
        for invalid in ({"order_id": 0}, {"order_id": "3"}, {"order_id": 3, "extra": 1},
                        {"order_id": 3, "user_id": 99}, {"order_id": 3, "conversation_id": 99}):
            result = self.registry.validate_arguments("lookup_test_order", invalid)
            self.assertFalse(result.success)
            self.assertEqual(result.error.code, "TOOL_ARGUMENTS_INVALID")
        with self.assertRaises(ValidationError):
            ToolContext(user_id=7, conversation_id=11, order_id=3)
        self.assertNotIn("user_id", self.tool.input_schema["properties"])
        nested = self.registry.execute("lookup_test_order", self.context, {"order_id": 3, "extra": {"user_id": 99}})
        self.assertEqual(nested.error.code, "TOOL_ARGUMENTS_INVALID")

    def test_rejects_schema_with_trusted_fields_or_unrestricted_extras(self):
        class UnsafeArguments(BaseModel):
            model_config = ConfigDict(extra="forbid")
            user_id: int

        class UnsafeTool(LookupTool):
            name = "unsafe"
            input_model = UnsafeArguments

        with self.assertRaisesRegex(ValueError, "Trusted"):
            self.registry.register(UnsafeTool())

        class OpenArguments(BaseModel):
            order_id: int

        class OpenTool(LookupTool):
            name = "open"
            input_model = OpenArguments

        with self.assertRaisesRegex(ValueError, "forbid extra"):
            self.registry.register(OpenTool())

    def test_unknown_tool_is_explicit(self):
        with self.assertRaises(UnknownToolError):
            self.registry.get("absent")
        with self.assertRaises(UnknownToolError):
            self.registry.validate_arguments("absent", {})
        result = self.registry.execute("absent", self.context, {})
        self.assertEqual(result.error.code, "UNKNOWN_TOOL")

    def test_result_shapes_and_execution(self):
        result = self.registry.execute("lookup_test_order", self.context, {"order_id": 3})
        self.assertEqual(result.model_dump(exclude_none=True), {"success": True, "data": {"order_id": 3, "owner_id": 7}})
        self.assertEqual(self.tool.calls[0][0], self.context)
        self.assertEqual(self.tool.calls[0][1], LookupArguments(order_id=3))
        self.assertEqual(len(self.tool.calls), 1)
        invalid = self.registry.execute("lookup_test_order", self.context, {"order_id": -1})
        self.assertEqual(invalid.error.code, "TOOL_ARGUMENTS_INVALID")
        self.assertEqual(len(self.tool.calls), 1)
        failure = ToolResult.failure("ORDER_NOT_FOUND", "订单不存在")
        self.assertEqual(failure.model_dump(exclude_none=True), {
            "success": False, "error": {"code": "ORDER_NOT_FOUND", "message": "订单不存在"}
        })
        with self.assertRaises(ValidationError):
            ToolResult(success=True, error={"code": "X", "message": "bad"})
        with self.assertRaises(ValidationError):
            ToolResult.ok(object())

    def test_business_exception_becomes_result_technical_exception_propagates(self):
        self.registry.register(MissingTool())
        self.registry.register(BrokenTool())
        result = self.registry.execute("missing_test_order", self.context, {"order_id": 3})
        self.assertEqual(result.error.code, "ORDER_NOT_FOUND")
        self.assertNotIn("traceback", result.model_dump_json())
        with self.assertRaisesRegex(RuntimeError, "database is down"):
            self.registry.execute("broken_test_order", self.context, {"order_id": 3})
