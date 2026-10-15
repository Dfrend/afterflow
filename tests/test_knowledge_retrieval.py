from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.constants import KNOWLEDGE_EMBEDDING_DIMENSIONS
from app.db.base import Base
from app.repositories.knowledge_index import KnowledgeIndexRepository
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.schemas.knowledge_retrieval import (
    KnowledgeRetrievalRequest,
    KnowledgeScopeFilter,
    RetrievalMethod,
)
from app.services.knowledge import KnowledgeService
from app.services.knowledge_embeddings import DeterministicEmbeddingProvider
from app.services.knowledge_index import KnowledgeIndexPipeline
from app.services.knowledge_retrieval import KnowledgeRetrievalService


KNOWLEDGE_ROOT = Path(__file__).resolve().parents[1] / "knowledge"


class MappedEmbeddingProvider:
    dimensions = KNOWLEDGE_EMBEDDING_DIMENSIONS

    def embed_text(self, text: str) -> list[float]:
        # The query and explicitly marked target section share a semantic vector.
        vector = [0.0] * self.dimensions
        vector[0 if text == "无线耳机左侧听不见" or "semantic-left" in text else 1] = 1.0
        return vector

    def embed_batch(self, texts):
        return [self.embed_text(text) for text in texts]


def write_doc(
    root: Path,
    document_id: str,
    *,
    title: str,
    knowledge_type: str = "TROUBLESHOOTING",
    topic: str = "AUDIO",
    scope: str = "PRODUCT",
    scope_key: str = "product_a",
    heading: str,
    content: str,
) -> Path:
    path = root / f"{document_id}.md"
    topic_line = f"topic: {topic}\n" if topic else ""
    path.write_text(
        "---\n"
        f"id: {document_id}\n"
        f"title: {title}\n"
        f"knowledge_type: {knowledge_type}\n"
        f"{topic_line}"
        f"scope: {scope}\n"
        f"scope_key: {scope_key}\n"
        "---\n"
        "# Main\n\n"
        f"## {heading}\n\n"
        f"{content}\n",
        encoding="utf-8",
    )
    return path


class KnowledgeRetrievalServiceTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.repository = KnowledgeIndexRepository(
            sessionmaker(bind=self.engine, expire_on_commit=False)
        )

    def tearDown(self):
        self.engine.dispose()

    def index(self, root: Path, provider=None):
        provider = provider or MappedEmbeddingProvider()
        pipeline = KnowledgeIndexPipeline(
            KnowledgeService(root), self.repository, provider
        )
        result = pipeline.rebuild_all()
        return pipeline, result

    def retrieval(self, provider=None, **kwargs):
        return KnowledgeRetrievalService(
            self.repository, provider or MappedEmbeddingProvider(), **kwargs
        )

    def test_existing_exact_left_ear_query_hits_the_troubleshooting_section(self):
        pipeline, result = self.index(KNOWLEDGE_ROOT, DeterministicEmbeddingProvider())
        response = self.retrieval(DeterministicEmbeddingProvider()).search(
            KnowledgeRetrievalRequest(
                query="左耳无声",
                scope_filters=[KnowledgeScopeFilter(
                    scope=KnowledgeScope.PRODUCT,
                    scope_key="seed_wireless_earbuds",
                )],
                knowledge_type=KnowledgeType.TROUBLESHOOTING,
                top_k=3,
            )
        )
        self.assertEqual((result.document_count, result.chunk_count), (10, 14))
        self.assertTrue(response.results)
        self.assertEqual(
            response.results[0].document_id,
            "seed_wireless_earbuds_troubleshooting",
        )
        self.assertEqual(response.results[0].heading, "单侧无声或单侧断连")
        self.assertEqual(response.results[0].title, "Seed Wireless Earbuds 故障排查")
        self.assertGreater(response.results[0].lexical_score, 0)

    def test_synonymous_query_is_recalled_by_vector_and_reports_observation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_doc(
                root, "left_audio", title="Left audio", heading="单侧音频排查",
                content="semantic-left: check the connection and retry playback.",
            )
            write_doc(
                root, "gpu_help", title="GPU help", scope_key="product_b",
                heading="GPU troubleshooting", content="Check the graphics temperature.",
            )
            self.index(root)
            response = self.retrieval().search(KnowledgeRetrievalRequest(
                query="无线耳机左侧听不见",
                scope_filters=[KnowledgeScopeFilter(
                    scope=KnowledgeScope.PRODUCT, scope_key="product_a"
                )],
                top_k=5,
            ))

        self.assertEqual([item.document_id for item in response.results], ["left_audio"])
        self.assertEqual(response.results[0].retrieval_method, RetrievalMethod.VECTOR)
        self.assertIsNone(response.results[0].lexical_score)
        self.assertGreaterEqual(response.results[0].vector_score, 0.99)
        self.assertEqual(response.observation.candidate_count, 1)
        self.assertEqual(response.observation.returned_chunk_ids, ["left_audio:单侧音频排查"])
        self.assertEqual(response.observation.retrieval_method, [RetrievalMethod.VECTOR])
        self.assertGreaterEqual(response.observation.latency_ms, 0)
        self.assertEqual(response.observation.scores[0].evidence_id, "left_audio:单侧音频排查")

    def test_hybrid_hit_is_merged_once_and_relevant_chunk_ranks_first(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_doc(
                root, "left_audio", title="Left audio", heading="无线耳机左侧听不见",
                content="semantic-left: check the connection and retry playback.",
            )
            write_doc(
                root, "unrelated", title="Unrelated", scope_key="product_a",
                heading="GPU troubleshooting", content="Check graphics temperature.",
            )
            self.index(root)
            response = self.retrieval().search(KnowledgeRetrievalRequest(
                query="无线耳机左侧听不见", top_k=5,
                scope_filters=[KnowledgeScopeFilter(
                    scope=KnowledgeScope.PRODUCT, scope_key="product_a"
                )],
            ))

        self.assertEqual(response.results[0].document_id, "left_audio")
        left = next(item for item in response.results if item.document_id == "left_audio")
        self.assertEqual(left.retrieval_method, RetrievalMethod.HYBRID)
        self.assertIsNotNone(left.lexical_score)
        self.assertIsNotNone(left.vector_score)
        self.assertEqual(len({item.evidence_id for item in response.results}), len(response.results))
        self.assertEqual(response.observation.returned_chunk_ids.count(left.evidence_id), 1)

    def test_scope_type_and_topic_filters_isolate_candidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_doc(
                root, "product_a_trouble", title="A trouble", heading="Pairing steps",
                content="Bluetooth pairing steps for this device.",
            )
            write_doc(
                root, "product_b_trouble", title="B trouble", scope_key="product_b",
                heading="Pairing steps", content="Bluetooth pairing steps for another device.",
            )
            write_doc(
                root, "product_a_faq", title="A FAQ", knowledge_type="FAQ",
                heading="Pairing FAQ", content="Bluetooth pairing FAQ answer.",
            )
            write_doc(
                root, "store_doc", title="Store help", scope="STORE",
                scope_key="demo_store", topic="RETURNS", heading="Return steps",
                content="Return item dropoff instructions.",
            )
            self.index(root)
            service = self.retrieval()
            product_response = service.search(KnowledgeRetrievalRequest(
                query="Bluetooth pairing steps", top_k=10,
                scope_filters=[KnowledgeScopeFilter(
                    scope=KnowledgeScope.PRODUCT, scope_key="product_a"
                )],
                knowledge_type=KnowledgeType.TROUBLESHOOTING,
                topic="AUDIO",
            ))
            store_response = service.search(KnowledgeRetrievalRequest(
                query="return item dropoff", top_k=5,
                scope_filters=[KnowledgeScopeFilter(
                    scope=KnowledgeScope.STORE, scope_key="demo_store"
                )],
            ))

        self.assertEqual(
            {item.document_id for item in product_response.results},
            {"product_a_trouble"},
        )
        self.assertEqual(
            {item.document_id for item in store_response.results}, {"store_doc"}
        )
        self.assertEqual(store_response.results[0].scope, KnowledgeScope.STORE)
        self.assertEqual(store_response.results[0].scope_key, "demo_store")

    def test_irrelevant_query_can_return_empty_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_doc(
                root, "left_audio", title="Left audio", heading="单侧音频排查",
                content="semantic-left: check the connection and retry playback.",
            )
            self.index(root)
            response = self.retrieval().search(KnowledgeRetrievalRequest(
                query="火星环形山的气候统计", top_k=5,
                scope_filters=[KnowledgeScopeFilter(
                    scope=KnowledgeScope.PRODUCT, scope_key="product_a"
                )],
            ))

        self.assertEqual(response.results, [])
        self.assertEqual(response.observation.candidate_count, 0)
        self.assertEqual(response.observation.returned_chunk_ids, [])

    def test_equal_rank_order_is_stable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_doc(root, "doc_b", title="B", heading="Pairing", content="Bluetooth pairing.")
            write_doc(root, "doc_a", title="A", heading="Pairing", content="Bluetooth pairing.")
            self.index(root)
            request = KnowledgeRetrievalRequest(query="Bluetooth pairing", top_k=5,
                scope_filters=[KnowledgeScopeFilter(scope=KnowledgeScope.PRODUCT, scope_key="product_a")])
            service = self.retrieval()
            first = service.search(request)
            second = service.search(request)

        self.assertEqual(
            [item.evidence_id for item in first.results],
            [item.evidence_id for item in second.results],
        )
        self.assertEqual(
            [item.evidence_id for item in first.results], ["doc_a:pairing", "doc_b:pairing"]
        )

    def test_search_knowledge_tool_uses_real_retrieval_core(self):
        from app.agent.tools import ToolContext
        from app.agent.tools.builtin.knowledge import SearchKnowledgeArguments, SearchKnowledgeTool

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_doc(
                root, "seed_audio_help", title="Seed audio help",
                scope_key="seed_wireless_earbuds", heading="left ear silent",
                content="left ear silent troubleshooting: reconnect and test playback.",
            )
            write_doc(
                root, "other_gpu_help", title="GPU help",
                scope_key="unrelated_gpu", heading="graphics temperature",
                content="GPU overheating and graphics temperature troubleshooting.",
            )
            self.index(root, DeterministicEmbeddingProvider())
            tool = SearchKnowledgeTool(self.retrieval(DeterministicEmbeddingProvider()))
            result = tool.execute(
                ToolContext(
                    user_id=1, conversation_id=1,
                    trusted_knowledge_scopes=(KnowledgeScopeFilter(
                        scope=KnowledgeScope.PRODUCT, scope_key="seed_wireless_earbuds",
                    ),),
                ),
                SearchKnowledgeArguments(query="left ear silent", knowledge_type="TROUBLESHOOTING"),
            )

        self.assertTrue(result.success)
        self.assertEqual(len(result.data), 1)
        evidence = result.data[0]
        self.assertEqual(evidence["evidence_id"], "seed_audio_help:left_ear_silent")
        self.assertEqual(evidence["document_id"], "seed_audio_help")
        self.assertEqual(evidence["chunk_id"], "left_ear_silent")
        self.assertEqual(evidence["knowledge_type"], "TROUBLESHOOTING")
        self.assertEqual(evidence["scope_key"], "seed_wireless_earbuds")
        self.assertIn(evidence["retrieval_method"], {"LEXICAL", "HYBRID"})
        self.assertEqual(len({item["evidence_id"] for item in result.data}), 1)

if __name__ == "__main__":
    unittest.main()
