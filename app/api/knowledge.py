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
    knowledge_type: KnowledgeType | None = Query(default=None),
    topic: str | None = None,
    scope: KnowledgeScope | None = None,
    scope_key: str | None = Query(default=None, min_length=1),
) -> list[KnowledgeDocumentRead]:
    documents = _get_service().list_documents(
        knowledge_type=knowledge_type,
        topic=topic,
        scope=scope,
        scope_key=scope_key,
    )
    return [KnowledgeDocumentRead.model_validate(document) for document in documents]


@router.get("/{document_id}", response_model=KnowledgeDocumentRead)
def get_knowledge(document_id: str) -> KnowledgeDocumentRead:
    service = _get_service()
    document = service.get_document(document_id)
    return KnowledgeDocumentRead.model_validate(document)
