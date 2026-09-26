from abc import ABC, abstractmethod
from collections.abc import Sequence

from app.agent.types import LLMMessage, LLMResponse, ToolDefinition


class LLMClient(ABC):
    @abstractmethod
    def generate(
        self, messages: Sequence[LLMMessage], tools: Sequence[ToolDefinition]
    ) -> LLMResponse:
        """Return one final answer or one tool call."""
