from __future__ import annotations

import math
import re
from time import perf_counter

from app.constants import KNOWLEDGE_EMBEDDING_DIMENSIONS
from app.repositories.knowledge_index import (
    KnowledgeIndexPersistenceError,
    KnowledgeIndexRepository,
)
from app.schemas.knowledge_index import KnowledgeIndexEntry
from app.schemas.knowledge_retrieval import (
    KnowledgeRetrievalObservation,
    KnowledgeRetrievalRequest,
    KnowledgeRetrievalResponse,
    KnowledgeRetrievalResult,
    KnowledgeScopeFilter,
    RetrievalMethod,
    RetrievalScoreObservation,
)
from app.services.knowledge_embeddings import EmbeddingProvider
from app.services.knowledge_index import lexicalize_text


class KnowledgeRetrievalError(RuntimeError):
    """Embedding or index failure during an independent Knowledge retrieval."""


class KnowledgeScopeRequiredError(ValueError):
    """A retrieval caller omitted the explicit applicability boundary."""


class KnowledgeRetrievalService:
    """Metadata-filtered lexical/vector retrieval with deterministic hybrid ranking."""

    def __init__(
        self,
        repository: KnowledgeIndexRepository,
        embedding_provider: EmbeddingProvider,
        *,
        lexical_weight: float = 0.5,
        vector_weight: float = 0.5,
        minimum_vector_similarity: float = 0.28,
        candidate_multiplier: int = 4,
        max_candidates: int = 100,
    ) -> None:
        if (
            not math.isfinite(lexical_weight)
            or not math.isfinite(vector_weight)
            or lexical_weight < 0
            or vector_weight < 0
            or lexical_weight + vector_weight <= 0
        ):
            raise ValueError(
                "retrieval weights must be finite, non-negative, and sum to a positive value"
            )
        if (
            not math.isfinite(minimum_vector_similarity)
            or not -1 <= minimum_vector_similarity <= 1
        ):
            raise ValueError("minimum_vector_similarity must be between -1 and 1")
        if candidate_multiplier <= 0 or max_candidates <= 0:
            raise ValueError("candidate limits must be positive")
        if vector_weight > 0 and embedding_provider.dimensions != KNOWLEDGE_EMBEDDING_DIMENSIONS:
            raise ValueError(
                "query embedding dimension mismatch: expected "
                f"{KNOWLEDGE_EMBEDDING_DIMENSIONS}, got {embedding_provider.dimensions}"
            )
        weight_sum = lexical_weight + vector_weight
        self.lexical_weight = lexical_weight / weight_sum
        self.vector_weight = vector_weight / weight_sum
        self._lexical_enabled = self.lexical_weight > 0
        self._vector_enabled = self.vector_weight > 0
        self.minimum_vector_similarity = minimum_vector_similarity
        self.candidate_multiplier = candidate_multiplier
        self.max_candidates = max_candidates
        self.repository = repository
        self.embedding_provider = embedding_provider

    def search(self, request: KnowledgeRetrievalRequest) -> KnowledgeRetrievalResponse:
        # Reject before embedding or database access. Empty never means all scopes.
        if not request.scope_filters:
            raise KnowledgeScopeRequiredError("Knowledge retrieval requires explicit scope_filters")
        started = perf_counter()
        scope_filters = [
            (scope_filter.scope, scope_filter.scope_key)
            for scope_filter in request.scope_filters
        ]
        candidate_limit = min(
            max(request.top_k * self.candidate_multiplier, request.top_k),
            self.max_candidates,
        )
        # Single CJK characters are too common to be useful lexical terms;
        # retain bigrams/full tokens while keeping the source index unchanged.
        query_terms = lexicalize_text(request.query).split()
        unique_terms = dict.fromkeys(
            term for term in query_terms
            if not (len(term) == 1 and re.fullmatch(r"[\u3400-\u9fff]", term))
        )
        terms = tuple(list(unique_terms)[:256])
        try:
            lexical_hits = self.repository.search_lexical(
                terms,
                scope_filters=scope_filters,
                knowledge_type=request.knowledge_type,
                topic=request.topic,
                limit=candidate_limit,
            ) if self._lexical_enabled else []
            if self._vector_enabled:
                query_vector = self._embed_query(request.query)
                vector_hits = self.repository.search_vector(
                    query_vector,
                    scope_filters=scope_filters,
                    knowledge_type=request.knowledge_type,
                    topic=request.topic,
                    limit=candidate_limit,
                )
            else:
                vector_hits = []
        except KnowledgeIndexPersistenceError as exc:
            raise KnowledgeRetrievalError(f"Knowledge index query failed: {exc}") from exc

        lexical_by_id = {hit.entry.evidence_id: hit for hit in lexical_hits if hit.score > 0}
        vector_by_id = {
            hit.entry.evidence_id: hit
            for hit in vector_hits
            if hit.score >= self.minimum_vector_similarity
        }
        candidate_ids = set(lexical_by_id) | set(vector_by_id)
        max_lexical = max((hit.score for hit in lexical_by_id.values()), default=0.0)
        ranked: list[KnowledgeRetrievalResult] = []
        for evidence_id in candidate_ids:
            lexical_hit = lexical_by_id.get(evidence_id)
            vector_hit = vector_by_id.get(evidence_id)
            entry = lexical_hit.entry if lexical_hit is not None else vector_hit.entry
            lexical_score = lexical_hit.score if lexical_hit is not None else None
            vector_score = vector_hit.score if vector_hit is not None else None
            normalized_lexical = (
                lexical_score / max_lexical
                if lexical_score is not None and max_lexical
                else 0.0
            )
            normalized_vector = (
                min(1.0, max(0.0, (vector_score + 1.0) / 2.0))
                if vector_score is not None else 0.0
            )
            final_score = (
                self.lexical_weight * normalized_lexical
                + self.vector_weight * normalized_vector
            )
            method = (
                RetrievalMethod.HYBRID
                if lexical_hit is not None and vector_hit is not None
                else RetrievalMethod.LEXICAL
                if lexical_hit is not None
                else RetrievalMethod.VECTOR
            )
            ranked.append(
                self._result(entry, lexical_score, vector_score, final_score, method)
            )

        ranked.sort(key=lambda item: (-item.final_score, item.document_id, item.chunk_id))
        results = ranked[:request.top_k]
        methods = list(dict.fromkeys(result.retrieval_method for result in ranked))
        observation = KnowledgeRetrievalObservation(
            query=request.query,
            scope_filters=request.scope_filters,
            knowledge_type=request.knowledge_type,
            topic=request.topic,
            candidate_count=len(candidate_ids),
            returned_chunk_ids=[result.evidence_id for result in results],
            retrieval_method=methods,
            scores=[
                RetrievalScoreObservation(
                    evidence_id=result.evidence_id,
                    lexical_score=result.lexical_score,
                    vector_score=result.vector_score,
                    final_score=result.final_score,
                    retrieval_method=result.retrieval_method,
                )
                for result in ranked
            ],
            latency_ms=max(0.0, (perf_counter() - started) * 1000.0),
        )
        return KnowledgeRetrievalResponse(results=results, observation=observation)

    def _embed_query(self, query: str) -> list[float]:
        try:
            vector = self.embedding_provider.embed_text(query)
        except Exception as exc:
            raise KnowledgeRetrievalError(f"query embedding failed: {exc}") from exc
        if (
            not isinstance(vector, (list, tuple))
            or len(vector) != KNOWLEDGE_EMBEDDING_DIMENSIONS
        ):
            actual = len(vector) if isinstance(vector, (list, tuple)) else "invalid"
            raise KnowledgeRetrievalError(
                "query embedding dimension mismatch: expected "
                f"{KNOWLEDGE_EMBEDDING_DIMENSIONS}, got {actual}"
            )
        values = []
        for value in vector:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise KnowledgeRetrievalError("query embedding contains a non-numeric value")
            value = float(value)
            if not math.isfinite(value):
                raise KnowledgeRetrievalError("query embedding contains a non-finite value")
            values.append(value)
        return values

    @staticmethod
    def _result(
        entry: KnowledgeIndexEntry,
        lexical_score: float | None,
        vector_score: float | None,
        final_score: float,
        method: RetrievalMethod,
    ) -> KnowledgeRetrievalResult:
        return KnowledgeRetrievalResult(
            document_id=entry.document_id,
            chunk_id=entry.chunk_id,
            title=entry.title,
            heading=entry.heading,
            content=entry.content,
            knowledge_type=entry.knowledge_type,
            topic=entry.topic,
            scope=entry.scope,
            scope_key=entry.scope_key,
            lexical_score=lexical_score,
            vector_score=vector_score,
            final_score=final_score,
            retrieval_method=method,
        )
