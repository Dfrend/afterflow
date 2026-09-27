"""Tool lookup, argument validation, and dispatch without business rules."""

from typing import Any

from pydantic import BaseModel, ValidationError

from app.agent.tools.base import Tool, ToolContext, ToolSideEffect
from app.agent.tools.results import ToolResult
from app.agent.types import ToolDefinition
from app.core.exceptions import BusinessException


TRUSTED_FIELDS = frozenset({
    "user_id", "conversation_id", "agent_run_id", "agent_step_no",
})


def _contains_trusted_field(value: Any) -> bool:
    if isinstance(value, dict):
        return bool(TRUSTED_FIELDS.intersection(value)) or any(
            _contains_trusted_field(nested) for nested in value.values()
        )
    if isinstance(value, list):
        return any(_contains_trusted_field(nested) for nested in value)
    return False


class UnknownToolError(LookupError):
    """A requested Tool has not been registered."""


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if not isinstance(tool, Tool):
            raise TypeError("Registered object must implement Tool")
        if not isinstance(tool.name, str) or not tool.name.strip():
            raise ValueError("Tool name must be nonblank")
        if tool.name in self._tools:
            raise ValueError(f"Tool name already registered: {tool.name}")
        if not isinstance(tool.description, str) or not tool.description.strip():
            raise ValueError("Tool description must be nonblank")
        if not isinstance(tool.input_model, type) or not issubclass(tool.input_model, BaseModel):
            raise TypeError("Tool input_model must be a Pydantic model")
        if tool.input_model.model_config.get("extra") != "forbid":
            raise ValueError("Tool input_model must forbid extra arguments")
        if _contains_trusted_field(tool.input_schema):
            raise ValueError("Trusted ToolContext fields cannot be Tool arguments")
        if not isinstance(tool.side_effect, ToolSideEffect):
            raise ValueError("Tool side_effect must be a ToolSideEffect")
        if not isinstance(tool.requires_confirmation, bool) or not isinstance(tool.terminal_on_success, bool):
            raise ValueError("Tool metadata flags must be boolean")
        self._tools[tool.name] = tool

    def get(self, tool_name: str) -> Tool:
        try:
            return self._tools[tool_name]
        except KeyError as exc:
            raise UnknownToolError(f"Unknown tool: {tool_name}") from exc

    def list_definitions(self) -> list[ToolDefinition]:
        return [tool.definition() for tool in self._tools.values()]

    def validate_arguments(self, tool_name: str, arguments: dict[str, Any]) -> BaseModel | ToolResult:
        tool = self.get(tool_name)
        if not isinstance(arguments, dict) or _contains_trusted_field(arguments):
            return ToolResult.failure("TOOL_ARGUMENTS_INVALID", "Tool arguments are invalid")
        try:
            return tool.input_model.model_validate(arguments, strict=True)
        except ValidationError:
            return ToolResult.failure("TOOL_ARGUMENTS_INVALID", "Tool arguments are invalid")

    def execute(self, tool_name: str, context: ToolContext, arguments: dict[str, Any]) -> ToolResult:
        if not isinstance(context, ToolContext):
            raise TypeError("Tool context must be supplied by Runtime")
        try:
            validated = self.validate_arguments(tool_name, arguments)
        except UnknownToolError:
            return ToolResult.failure("UNKNOWN_TOOL", "Requested tool is not available")
        if isinstance(validated, ToolResult):
            return validated
        tool = self.get(tool_name)
        try:
            result = tool.execute(context, validated)
            if not isinstance(result, ToolResult):
                raise TypeError("Tool must return ToolResult")
            return result
        except BusinessException as exc:
            return ToolResult.failure(exc.code, exc.message)
