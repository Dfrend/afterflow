from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.schemas.knowledge import KnowledgeScope, KnowledgeType


class KnowledgeIndexEntry(BaseModel):
    """Persisted, retrieval-ready projection of one KnowledgeChunk."""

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
    source_path: str
    lexical_text: str
    embedding: tuple[float, ...]

    @property
    def evidence_id(self) -> str:
        return f"{self.document_id}:{self.chunk_id}"


class KnowledgeIndexHit(BaseModel):
    """A metadata-complete index entry and its raw retrieval score."""

    model_config = ConfigDict(frozen=True)

    entry: KnowledgeIndexEntry
    score: float
