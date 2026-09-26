from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_support_agent
from app.db.session import get_db
from app.models import SupportAgent
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.handoffs import HandoffRepository
from app.repositories.orders import OrderRepository
from app.repositories.support_agents import SupportAgentRepository
from app.schemas.conversations import MessageCreate, MessageRead
from app.schemas.human_review import (
    CloseHandoffRequest,
    HandoffDetailRead,
    HandoffQueueRead,
    HumanWarrantyDecisionRead,
    ManualWarrantyApproveRequest,
    ManualWarrantyRejectRequest,
    WarrantyReviewApproveRequest,
    WarrantyReviewRejectRequest,
)
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService
from app.services.human_review import HumanReviewService
from app.services.orders import OrderService
from app.services.support_agents import SupportAgentService


router = APIRouter(prefix="/support", tags=["support"])


def get_human_review_service(db: Annotated[Session, Depends(get_db)]) -> HumanReviewService:
    conversations = ConversationRepository(db)
    messages = MessageRepository(db)
    handoffs = HandoffRepository(db)
    support_agents = SupportAgentRepository(db)
    return HumanReviewService(
        handoffs=handoffs,
        messages=messages,
        handoff_service=HandoffService(handoffs, conversations, support_agents),
        conversation_service=ConversationService(conversations, messages),
        support_agents=SupportAgentService(support_agents),
        conversations=conversations,
        after_sales=AfterSalesRepository(db),
        orders=OrderService(OrderRepository(db)),
    )


@router.get("/handoffs", response_model=list[HandoffQueueRead])
def list_handoffs(
    human_review: Annotated[HumanReviewService, Depends(get_human_review_service)],
    support_agent: Annotated[SupportAgent, Depends(get_current_support_agent)],
) -> list[HandoffQueueRead]:
    return [HandoffQueueRead.model_validate(ticket)
            for ticket in human_review.list_handoffs(support_agent.id)]


@router.get("/handoffs/{ticket_id}", response_model=HandoffDetailRead)
def get_handoff(
    ticket_id: int,
    human_review: Annotated[HumanReviewService, Depends(get_human_review_service)],
    support_agent: Annotated[SupportAgent, Depends(get_current_support_agent)],
) -> HandoffDetailRead:
    return HandoffDetailRead.model_validate(human_review.get_handoff(ticket_id, support_agent.id))


@router.post("/handoffs/{ticket_id}/accept", response_model=HandoffDetailRead)
def accept_handoff(
    ticket_id: int,
    human_review: Annotated[HumanReviewService, Depends(get_human_review_service)],
    support_agent: Annotated[SupportAgent, Depends(get_current_support_agent)],
) -> HandoffDetailRead:
    return HandoffDetailRead.model_validate(human_review.accept_handoff(ticket_id, support_agent.id))


@router.get("/handoffs/{ticket_id}/messages", response_model=list[MessageRead])
def list_conversation_messages(
    ticket_id: int,
    human_review: Annotated[HumanReviewService, Depends(get_human_review_service)],
    support_agent: Annotated[SupportAgent, Depends(get_current_support_agent)],
) -> list[MessageRead]:
    return [MessageRead.model_validate(message)
            for message in human_review.list_conversation_messages(ticket_id, support_agent.id)]


@router.post("/handoffs/{ticket_id}/messages", response_model=MessageRead,
             status_code=status.HTTP_201_CREATED)
def add_human_message(
    ticket_id: int,
    request: MessageCreate,
    human_review: Annotated[HumanReviewService, Depends(get_human_review_service)],
    support_agent: Annotated[SupportAgent, Depends(get_current_support_agent)],
) -> MessageRead:
    message = human_review.add_human_message(ticket_id, support_agent.id, request.content)
    return MessageRead.model_validate(message)


@router.post("/handoffs/{ticket_id}/warranty/approve", response_model=HumanWarrantyDecisionRead)
def approve_warranty_case(
    ticket_id: int,
    request: WarrantyReviewApproveRequest,
    human_review: Annotated[HumanReviewService, Depends(get_human_review_service)],
    support_agent: Annotated[SupportAgent, Depends(get_current_support_agent)],
) -> HumanWarrantyDecisionRead:
    case, message = human_review.approve_warranty_case(
        ticket_id, support_agent.id, request.resolution, request.review_note
    )
    return HumanWarrantyDecisionRead.model_validate({"case": case, "message": message})


@router.post("/handoffs/{ticket_id}/warranty/reject", response_model=HumanWarrantyDecisionRead)
def reject_warranty_case(
    ticket_id: int,
    request: WarrantyReviewRejectRequest,
    human_review: Annotated[HumanReviewService, Depends(get_human_review_service)],
    support_agent: Annotated[SupportAgent, Depends(get_current_support_agent)],
) -> HumanWarrantyDecisionRead:
    case, message = human_review.reject_warranty_case(
        ticket_id, support_agent.id, request.review_note
    )
    return HumanWarrantyDecisionRead.model_validate({"case": case, "message": message})


@router.post(
    "/handoffs/{ticket_id}/manual-warranty/approve",
    response_model=HumanWarrantyDecisionRead,
)
def approve_manual_warranty_eligibility(
    ticket_id: int,
    request: ManualWarrantyApproveRequest,
    human_review: Annotated[HumanReviewService, Depends(get_human_review_service)],
    support_agent: Annotated[SupportAgent, Depends(get_current_support_agent)],
) -> HumanWarrantyDecisionRead:
    case, message = human_review.approve_manual_warranty_eligibility(
        ticket_id, support_agent.id, request.reason
    )
    return HumanWarrantyDecisionRead.model_validate({"case": case, "message": message})


@router.post(
    "/handoffs/{ticket_id}/manual-warranty/reject",
    response_model=HandoffDetailRead,
)
def reject_manual_warranty_eligibility(
    ticket_id: int,
    request: ManualWarrantyRejectRequest,
    human_review: Annotated[HumanReviewService, Depends(get_human_review_service)],
    support_agent: Annotated[SupportAgent, Depends(get_current_support_agent)],
) -> HandoffDetailRead:
    ticket = human_review.reject_manual_warranty_eligibility(
        ticket_id, support_agent.id, request.review_note
    )
    return HandoffDetailRead.model_validate(ticket)


@router.post("/handoffs/{ticket_id}/close", response_model=HandoffDetailRead)
def close_handoff(
    ticket_id: int,
    request: CloseHandoffRequest,
    human_review: Annotated[HumanReviewService, Depends(get_human_review_service)],
    support_agent: Annotated[SupportAgent, Depends(get_current_support_agent)],
) -> HandoffDetailRead:
    ticket = human_review.close_handoff(
        ticket_id, support_agent.id, request.resolution_summary
    )
    return HandoffDetailRead.model_validate(ticket)
