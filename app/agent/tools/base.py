"""Tool metadata and trusted execution context."""

from abc import ABC, abstractmethod
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from app.agent.types import ToolDefinition
from app.agent.tools.results import ToolResult
from app.schemas.knowledge import KnowledgeScope
from app.schemas.knowledge_retrieval import KnowledgeScopeFilter


class ToolSideEffect(str, Enum):
    READ_ONLY = "READ_ONLY"
    WRITE = "WRITE"
    CONTROL = "CONTROL"


class ToolContext(BaseModel):
    """Trusted values supplied by Runtime, separate from model arguments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: int = Field(gt=0)
    conversation_id: int = Field(gt=0)
    # This tuple is turn-local. Non-platform entries must describe one coherent
    # product/order item, never a union of independently selected products.
    trusted_knowledge_scopes: tuple[KnowledgeScopeFilter, ...] = Field(default_factory=lambda: (
        KnowledgeScopeFilter(scope=KnowledgeScope.PLATFORM, scope_key="afterflow"),
    ))
    agent_run_id: int | None = Field(default=None, gt=0)
    agent_step_no: int | None = Field(default=None, gt=0)


class Tool(ABC):
    name: str
    description: str
    input_model: type[BaseModel]
    side_effect: ToolSideEffect = ToolSideEffect.READ_ONLY
    requires_confirmation: bool = False
    terminal_on_success: bool = False

    @property
    def input_schema(self) -> dict:
        return self.input_model.model_json_schema()

    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name,
            description=self.description,
            input_schema=self.input_schema,
        )

    @abstractmethod
    def execute(self, context: ToolContext, arguments: BaseModel) -> ToolResult:
        """Call an existing Service using validated arguments and trusted context."""

    def confirmation_summary(self, context: ToolContext, arguments: BaseModel) -> str:
        """Confirmable Tools supply a summary from validated data and Services."""
        raise NotImplementedError("Tool does not provide a confirmation summary")

    def confirmation_result_message(self, result: ToolResult) -> str:
        """Build a deterministic user reply after one confirmed execution."""
        raise NotImplementedError("Tool does not provide a confirmation result message")
