from fastapi import APIRouter, Query

from app.schemas.knowledge import (
    KnowledgeDocumentRead,
    KnowledgeScope,
    KnowledgeType,
)
from app.services.knowledge import (
    KnowledgeService,
)


router = APIRouter(prefix="/knowledge", tags=["knowledge"])


def _get_service() -> KnowledgeService:
    return KnowledgeService()


@router.get("", response_model=list[KnowledgeDocumentRead])
def list_knowledge(
    type: KnowledgeType | None = Query(default=None),
    scope: KnowledgeScope | None = None,
    category: str | None = None,
    brand: str | None = None,
    product_id: int | None = Query(default=None, gt=0),
) -> list[KnowledgeDocumentRead]:
    documents = _get_service().list_documents(
        type=type,
        scope=scope,
        category=category,
        brand=brand,
        product_id=product_id,
    )
    return [KnowledgeDocumentRead.model_validate(document) for document in documents]


@router.get("/{document_id}", response_model=KnowledgeDocumentRead)
def get_knowledge(document_id: str) -> KnowledgeDocumentRead:
    service = _get_service()
    document = service.get_document(document_id)
    return KnowledgeDocumentRead.model_validate(document)
