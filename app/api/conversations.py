from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session, sessionmaker

from app.agent.context import ContextBuilder
from app.agent.llm.deepseek import DeepSeekLLMClient
from app.agent.runtime import AgentRuntime
from app.agent.tools import ToolRegistry
from app.agent.tools.builtin import (
    register_action_tools,
    register_control_tools,
    register_read_only_tools,
)
from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.repositories.knowledge_index import KnowledgeIndexRepository
from app.models import User
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.confirmations import ConfirmationRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.schemas.conversations import (
    ConversationCreate, ConversationInteractionRead, ConversationRead, MessageCreate, MessageRead,
)
from app.schemas.confirmations import ConfirmationRead, PendingConfirmationRead
from app.services.after_sales import AfterSalesService
from app.services.conversation_interactions import ConversationInteractionService
from app.services.confirmations import ConfirmationService
from app.services.conversations import ConversationService
from app.services.knowledge import KnowledgeService
from app.services.knowledge_embeddings import create_embedding_provider
from app.services.knowledge_retrieval import KnowledgeRetrievalService
from app.services.handoffs import HandoffService
from app.services.orders import OrderService
from app.services.products import ProductService
from app.services.handoff_workflows import HandoffWorkflowService
from app.services.warranty_workflows import WarrantyWorkflowService


router = APIRouter(prefix="/conversations", tags=["conversations"])


def _service(db: Session) -> ConversationService:
    return ConversationService(ConversationRepository(db), MessageRepository(db))


def get_interaction_service(db: Annotated[Session, Depends(get_db)]) -> ConversationInteractionService:
    conversations = _service(db)

    def runtime_factory() -> AgentRuntime:
        orders = OrderService(OrderRepository(db))
        products = ProductService(ProductRepository(db))
        after_sales = AfterSalesService(AfterSalesRepository(db), orders, products)
        tools = ToolRegistry()
        register_read_only_tools(
            tools,
            order_service=orders,
            product_service=products,
            after_sales_service=after_sales,
            knowledge_service=KnowledgeService(),
            knowledge_retrieval_service=KnowledgeRetrievalService(
                KnowledgeIndexRepository(sessionmaker(bind=db.get_bind())),
                create_embedding_provider(),
            ),
        )
        conversation_repository = ConversationRepository(db)
        handoffs = HandoffService(HandoffRepository(db), conversation_repository)
        handoff_workflow = HandoffWorkflowService(
            handoffs,
            conversations,
            ConfirmationRepository(db),
        )
        warranty_workflow = WarrantyWorkflowService(
            after_sales, handoffs, handoff_workflow
        )
        register_action_tools(tools, order_service=orders, after_sales_service=after_sales,
                              warranty_workflow=warranty_workflow)
        register_control_tools(tools, handoff_workflow=handoff_workflow)
        confirmations = ConfirmationService(ConfirmationRepository(db), ConversationRepository(db), tools)
        return AgentRuntime(conversations, ContextBuilder(conversations, tools), DeepSeekLLMClient(),
                            tools, confirmations)

    return ConversationInteractionService(conversations, runtime_factory)


@router.post("", response_model=ConversationRead, status_code=status.HTTP_201_CREATED)
def create_conversation(db: Annotated[Session, Depends(get_db)],
                        user: Annotated[User, Depends(get_current_user)],
                        request: ConversationCreate | None = None) -> ConversationRead:
    return ConversationRead.model_validate(_service(db).create_conversation(user.id))


@router.get("", response_model=list[ConversationRead])
def list_conversations(db: Annotated[Session, Depends(get_db)],
                       user: Annotated[User, Depends(get_current_user)]) -> list[ConversationRead]:
    return [ConversationRead.model_validate(c) for c in _service(db).list_user_conversations(user.id)]


@router.get("/{conversation_id}", response_model=ConversationRead)
def get_conversation(conversation_id: int, db: Annotated[Session, Depends(get_db)],
                     user: Annotated[User, Depends(get_current_user)]) -> ConversationRead:
    return ConversationRead.model_validate(_service(db).get_conversation(conversation_id, user.id))


@router.get("/{conversation_id}/pending-confirmation", response_model=PendingConfirmationRead)
def get_pending_confirmation(
    conversation_id: int,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
) -> PendingConfirmationRead:
    confirmations = ConfirmationService(
        ConfirmationRepository(db), ConversationRepository(db)
    )
    pending = confirmations.get_pending(conversation_id, user.id)
    return PendingConfirmationRead(
        confirmation=ConfirmationRead.model_validate(pending) if pending is not None else None
    )


@router.get("/{conversation_id}/messages", response_model=list[MessageRead])
def list_messages(conversation_id: int, db: Annotated[Session, Depends(get_db)],
                  user: Annotated[User, Depends(get_current_user)]) -> list[MessageRead]:
    return [MessageRead.model_validate(m) for m in _service(db).list_messages(conversation_id, user.id)]


@router.post("/{conversation_id}/messages", response_model=ConversationInteractionRead, status_code=status.HTTP_201_CREATED)
def create_message(conversation_id: int, request: MessageCreate,
                   interaction: Annotated[ConversationInteractionService, Depends(get_interaction_service)],
                   user: Annotated[User, Depends(get_current_user)]) -> ConversationInteractionRead:
    result = interaction.post_user_message(conversation_id, user.id, request.content)
    return ConversationInteractionRead(
        user_message=MessageRead.model_validate(result.user_message),
        output_messages=[MessageRead.model_validate(message) for message in result.output_messages],
        conversation_status=result.conversation_status,
        confirmation=ConfirmationRead.model_validate(result.confirmation) if result.confirmation else None,
    )


@router.post("/{conversation_id}/close", response_model=ConversationRead)
def close_conversation(conversation_id: int, db: Annotated[Session, Depends(get_db)],
                       user: Annotated[User, Depends(get_current_user)]) -> ConversationRead:
    return ConversationRead.model_validate(_service(db).close_conversation(conversation_id, user.id))
