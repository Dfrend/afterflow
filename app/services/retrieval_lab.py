"""Explicit integration lab orchestration; not an Agent capability."""


from app.repositories.retrieval_lab import isolated_index_repository, public_snapshot, database_metadata
from app.services.knowledge import KnowledgeService
from app.services.knowledge_index import KnowledgeIndexPipeline
from app.services.knowledge_retrieval import KnowledgeRetrievalService


class RetrievalLabService:
    def __init__(self, engine, root, provider, schema):
        self.engine = engine
        self.schema = schema
        self.repository = isolated_index_repository(engine, schema)
        self.provider = provider
        self.knowledge = KnowledgeService(root)
        self.pipeline = KnowledgeIndexPipeline(self.knowledge, self.repository, provider, batch_size=8)

    @staticmethod
    def snapshot_public(engine):
        return public_snapshot(engine)

    def metadata(self):
        return database_metadata(self.engine, self.schema)

    def rebuild_acceptance(self):
        first = self.pipeline.rebuild_all()
        entries = self.pipeline.list_indexed_chunks()
        expected = {c.evidence_id for c in self.knowledge.list_chunks()}
        assert len(entries) == len(expected) == first.chunk_count
        assert {e.evidence_id for e in entries} == expected
        sentinel = entries[0].model_copy(update={"document_id": "t50_5_stale_sentinel", "chunk_id": "stale"})
        self.repository.replace_all([*entries, sentinel])
        assert self.pipeline.get_indexed_chunk(sentinel.document_id, sentinel.chunk_id)
        second = self.pipeline.rebuild_all()
        repeated = self.pipeline.list_indexed_chunks()
        assert {e.evidence_id for e in repeated} == expected
        assert len(repeated) == second.chunk_count == first.chunk_count
        assert self.pipeline.get_indexed_chunk(sentinel.document_id, sentinel.chunk_id) is None
        before = {e.evidence_id: (e.content, e.heading, e.scope, e.scope_key) for e in entries}
        after = {e.evidence_id: (e.content, e.heading, e.scope, e.scope_key) for e in repeated}
        assert before == after
        return {"document_count": first.document_count, "chunk_count": first.chunk_count,
                "rebuild_count": 2, "stable_identities": True, "stable_content_metadata": True,
                "stale_sentinel_removed": True, "duplicate_or_residual_chunks": 0,
                "embedding_dimensions": first.embedding_dimensions}

    def retrieval_modes(self, threshold=0.28):
        return {name: KnowledgeRetrievalService(self.repository, self.provider,
                lexical_weight=lexical, vector_weight=vector, minimum_vector_similarity=threshold)
                for name, lexical, vector in [("lexical_only", 1, 0), ("vector_only", 0, 1), ("hybrid", .5, .5)]}

