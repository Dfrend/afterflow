"""Build the provider-neutral LLM context from visible conversation history."""

from datetime import datetime
from importlib.resources import files

from app.agent.tools.registry import ToolRegistry
from app.agent.types import AgentContext, LLMMessage, LLMRole
from app.models.enums import MessageSenderType
from app.services.conversations import ConversationService


class ContextBuilder:
    def __init__(self, conversations: ConversationService, tools: ToolRegistry) -> None:
        self.conversations = conversations
        self.tools = tools
        self.system_prompt = (
            files("app.agent.prompts").joinpath("customer_service.md")
            .read_text(encoding="utf-8")
            .strip()
        )

    def build(self, conversation: object, *, current_time: datetime) -> AgentContext:
        """Read owned history through ConversationService and build an in-memory context.

        ``conversation`` is a Conversation returned by the Service. Only its
        identity fields are used; no relationship or database access occurs here.
        """
        if current_time.tzinfo is None or current_time.utcoffset() is None:
            raise ValueError("current_time must include a timezone")

        history = self.conversations.list_messages(conversation.id, conversation.user_id)
        messages = [
            LLMMessage(role=LLMRole.SYSTEM, content=self.system_prompt),
            LLMMessage(role=LLMRole.SYSTEM, content=f"当前时间：{current_time.isoformat(timespec='seconds')}"),
        ]
        messages.extend(self._map_message(message) for message in sorted(history, key=lambda item: item.sequence_no))
        return AgentContext(messages=messages, tools=self.tools.list_definitions())

    @staticmethod
    def _map_message(message: object) -> LLMMessage:
        if message.sender_type == MessageSenderType.USER:
            return LLMMessage(role=LLMRole.USER, content=message.content)
        if message.sender_type == MessageSenderType.AGENT:
            return LLMMessage(role=LLMRole.ASSISTANT, content=message.content)
        if message.sender_type == MessageSenderType.SYSTEM:
            return LLMMessage(role=LLMRole.ASSISTANT, content=f"[系统通知] {message.content}")
        if message.sender_type == MessageSenderType.HUMAN:
            return LLMMessage(role=LLMRole.ASSISTANT, content=f"[人工客服] {message.content}")
        raise ValueError(f"Unsupported conversation sender: {message.sender_type}")
