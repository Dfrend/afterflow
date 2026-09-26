"""In-memory values exchanged with an LLM client, never ORM records."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agent.exceptions import InvalidLLMResponse


class LLMRole(str, Enum):
    SYSTEM = "SYSTEM"
    USER = "USER"
    ASSISTANT = "ASSISTANT"
    TOOL = "TOOL"


class LLMMessage(BaseModel):
    role: LLMRole
    content: str | None = None
    tool_call_id: str | None = None
    tool_name: str | None = None
    arguments: dict[str, Any] | None = None
    reasoning_content: str | None = None


class ToolDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    input_schema: dict[str, Any]


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any]


class LLMResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    final_answer: str | None = None
    tool_call: ToolCall | None = None
    tool_call_content: str | None = None
    reasoning_content: str | None = None

    @model_validator(mode="after")
    def exactly_one_result(self) -> "LLMResponse":
        if (self.final_answer is None) == (self.tool_call is None):
            raise InvalidLLMResponse("LLM response must contain exactly one final answer or tool call")
        if self.final_answer is not None and not self.final_answer.strip():
            raise InvalidLLMResponse("Final answer cannot be blank")
        return self


class AgentContext(BaseModel):
    messages: list[LLMMessage] = Field(default_factory=list)
    tools: list[ToolDefinition] = Field(default_factory=list)
