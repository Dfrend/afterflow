"""Application orchestration for one Conversation message interaction."""

from collections.abc import Callable
from dataclasses import dataclass

from app.agent.exceptions import AgentRuntimeError, LLMError
from app.agent.runtime import AgentRuntime, ConfirmationTurnResult
from app.core.exceptions import AgentInteractionFailed, BusinessException
from app.models import ConfirmationRequest, ConversationStatus, Message
from app.services.conversations import ConversationService


@dataclass(frozen=True)
class ConversationInteractionResult:
    user_message: Message
    output_messages: tuple[Message, ...]
    conversation_status: ConversationStatus
    confirmation: ConfirmationRequest | None = None


class ConversationInteractionService:
    """Commit the user's message before any optional Agent work begins."""

    def __init__(
        self,
        conversations: ConversationService,
        runtime_factory: Callable[[], AgentRuntime],
    ) -> None:
        self.conversations = conversations
        self.runtime_factory = runtime_factory

    def post_user_message(
        self, conversation_id: int, user_id: int, content: str,
    ) -> ConversationInteractionResult:
        # ConversationService enforces ownership and the CLOSED/sender rules,
        # and commits the USER message before it returns.
        user_message = self.conversations.add_user_message(conversation_id, user_id, content)
        conversation = self.conversations.get_conversation_for_runtime(conversation_id)
        if conversation.status != ConversationStatus.AGENT_ACTIVE:
            return ConversationInteractionResult(user_message, (), conversation.status)

        try:
            output = self.runtime_factory().process_turn(conversation_id, user_message.id)
        except (AgentRuntimeError, LLMError, BusinessException) as exc:
            # The USER message was already committed. Avoid leaking provider
            # errors or claiming a reply was persisted.
            raise AgentInteractionFailed(
                "智能助手暂时无法完成回复，请稍后重试",
                details={"user_message_id": user_message.id},
            ) from exc
        status = self.conversations.get_conversation_for_runtime(conversation_id).status
        if isinstance(output, ConfirmationTurnResult):
            return ConversationInteractionResult(user_message, (output.message,), status, output.confirmation)
        return ConversationInteractionResult(user_message, (output,), status)
