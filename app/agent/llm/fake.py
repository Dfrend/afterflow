from collections import deque
from collections.abc import Sequence

from app.agent.exceptions import LLMError
from app.agent.llm.base import LLMClient
from app.agent.types import AgentContext, LLMMessage, LLMResponse, ToolDefinition


class FakeLLMClient(LLMClient):
    """Return scripted responses in order and retain snapshots of calls."""

    provider_name = "fake"
    model_name = None

    def __init__(self, responses: Sequence[LLMResponse | LLMError]) -> None:
        self._responses = deque(
            response.model_copy(deep=True) if isinstance(response, LLMResponse) else response
            for response in responses
        )
        self.calls: list[AgentContext] = []

    def generate(
        self, messages: Sequence[LLMMessage], tools: Sequence[ToolDefinition]
    ) -> LLMResponse:
        self.calls.append(
            AgentContext(
                messages=[message.model_copy(deep=True) for message in messages],
                tools=[tool.model_copy(deep=True) for tool in tools],
            )
        )
        if not self._responses:
            raise LLMError("Fake LLM responses exhausted")
        response = self._responses.popleft()
        if isinstance(response, LLMError):
            raise response
        return response.model_copy(deep=True)
