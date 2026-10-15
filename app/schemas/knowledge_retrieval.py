from __future__ import annotations

from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.knowledge import KnowledgeScope, KnowledgeType


NonEmptyKey = Annotated[str, Field(min_length=1, max_length=128)]


class KnowledgeScopeFilter(BaseModel):
    model_config = ConfigDict(frozen=True)

    scope: KnowledgeScope
    scope_key: NonEmptyKey

    @field_validator("scope_key")
    @classmethod
    def trim_scope_key(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("scope_key must not be blank")
        return value


class KnowledgeRetrievalRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    query: Annotated[str, Field(min_length=1, max_length=2000)]
    scope_filters: list[KnowledgeScopeFilter] = Field(default_factory=list)
    knowledge_type: KnowledgeType | None = None
    topic: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    top_k: int = Field(default=5, ge=1, le=100)

    @field_validator("query")
    @classmethod
    def trim_query(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("query must not be blank")
        return value

    @field_validator("topic")
    @classmethod
    def trim_topic(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("topic must not be blank")
        return value


class RetrievalMethod(str, Enum):
    METADATA = "METADATA"
    LEXICAL = "LEXICAL"
    VECTOR = "VECTOR"
    HYBRID = "HYBRID"


class KnowledgeRetrievalResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    document_id: str
    chunk_id: str
    title: str
    heading: str
    content: str
    knowledge_type: KnowledgeType
    topic: str | None
    scope: KnowledgeScope
    scope_key: str
    lexical_score: float | None
    vector_score: float | None
    final_score: float
    retrieval_method: RetrievalMethod

    @property
    def evidence_id(self) -> str:
        return f"{self.document_id}:{self.chunk_id}"


class RetrievalScoreObservation(BaseModel):
    model_config = ConfigDict(frozen=True)

    evidence_id: str
    lexical_score: float | None
    vector_score: float | None
    final_score: float
    retrieval_method: RetrievalMethod


class KnowledgeRetrievalObservation(BaseModel):
    model_config = ConfigDict(frozen=True)

    query: str
    scope_filters: list[KnowledgeScopeFilter]
    knowledge_type: KnowledgeType | None
    topic: str | None
    candidate_count: int
    returned_chunk_ids: list[str]
    retrieval_method: list[RetrievalMethod]
    scores: list[RetrievalScoreObservation]
    latency_ms: float


class KnowledgeRetrievalResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    results: list[KnowledgeRetrievalResult]
    observation: KnowledgeRetrievalObservation
