from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.schemas.knowledge_retrieval import RetrievalMethod


class KnowledgeEvidence(BaseModel):
    """Stable, chunk-level evidence returned by every Knowledge Tool."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    heading: str = Field(min_length=1)
    content: str = Field(min_length=1)
    knowledge_type: KnowledgeType
    topic: str | None = None
    scope: KnowledgeScope
    scope_key: str = Field(min_length=1)
    retrieval_method: RetrievalMethod
    retrieval_score: float | None = None

    @model_validator(mode="after")
    def stable_identity(self) -> "KnowledgeEvidence":
        expected = f"{self.document_id}:{self.chunk_id}"
        if self.evidence_id != expected:
            raise ValueError("evidence_id must equal document_id:chunk_id")
        return self
