"""In-memory values exchanged with an LLM client, never ORM records."""

from enum import Enum
from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StrictStr, model_validator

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


class AgentFinalAnswer(BaseModel):
    """Structured model output used for an accepted final answer."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    answer: str = Field(min_length=1)
    used_evidence_ids: list[StrictStr]

    @model_validator(mode="after")
    def answer_must_not_be_blank(self) -> "AgentFinalAnswer":
        if not self.answer.strip():
            raise InvalidLLMResponse("Final answer cannot be blank")
        return self


class LLMResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    answer: str | None = Field(
        default=None, validation_alias=AliasChoices("answer", "final_answer"),
    )
    used_evidence_ids: list[StrictStr] = Field(default_factory=list)
    tool_call: ToolCall | None = None
    tool_call_content: str | None = None
    reasoning_content: str | None = None
    provider_request_id: str | None = None
    response_model: str | None = None
    finish_reason: str | None = None
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)

    @property
    def final_answer(self) -> str | None:
        """Compatibility accessor; serialized contract uses `answer`."""
        return self.answer

    @model_validator(mode="after")
    def exactly_one_result(self) -> "LLMResponse":
        if (self.answer is None) == (self.tool_call is None):
            raise InvalidLLMResponse("LLM response must contain exactly one final answer or tool call")
        if self.answer is not None and not self.answer.strip():
            raise InvalidLLMResponse("Final answer cannot be blank")
        if self.tool_call is not None and self.used_evidence_ids:
            raise InvalidLLMResponse("Tool-call response cannot attribute final-answer evidence")
        return self


class AgentContext(BaseModel):
    messages: list[LLMMessage] = Field(default_factory=list)
    tools: list[ToolDefinition] = Field(default_factory=list)
