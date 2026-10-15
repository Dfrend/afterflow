import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pydantic import SecretStr
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import sessionmaker

from app.constants import KNOWLEDGE_EMBEDDING_DIMENSIONS
from app.core.config import Settings
from app.db.base import Base
from app.db.migrations import ensure_pgvector_extension, upgrade_legacy_schema
from app.models.knowledge_chunk_index import KnowledgeChunkIndex
from app.repositories.knowledge_index import (
    KnowledgeIndexPersistenceError,
    KnowledgeIndexRepository,
)
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.schemas.knowledge_index import KnowledgeIndexEntry
from app.services.knowledge import KnowledgeDocumentLoadError, KnowledgeService
from app.services.knowledge_embeddings import (
    DeterministicEmbeddingProvider,
    EmbeddingProviderError,
    HTTPCompatibleEmbeddingProvider,
    create_embedding_provider,
)
from app.services.knowledge_index import (
    KnowledgeIndexBuildError,
    KnowledgeIndexPipeline,
    lexicalize_text,
)


KNOWLEDGE_ROOT = Path(__file__).resolve().parents[1] / "knowledge"


def _write_document(root: Path, document_id: str, body: str) -> Path:
    path = root / f"{document_id}.md"
    path.write_text(
        "---\n"
        f"id: {document_id}\n"
        "title: Index test document\n"
        "knowledge_type: TROUBLESHOOTING\n"
        "topic: AUDIO\n"
        "scope: PRODUCT\n"
        "scope_key: seed_wireless_earbuds\n"
        "---\n"
        f"{body}",
        encoding="utf-8",
    )
    return path


class KnowledgeIndexPipelineTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.repository = KnowledgeIndexRepository(self.session_factory)

    def tearDown(self):
        self.engine.dispose()

    def pipeline(self, root: Path, provider=None, *, batch_size: int = 32):
        return KnowledgeIndexPipeline(
            KnowledgeService(root),
            self.repository,
            provider or DeterministicEmbeddingProvider(),
            batch_size=batch_size,
        )

    def test_existing_knowledge_is_indexed_with_identity_metadata_lexical_and_vector(self):
        pipeline = self.pipeline(KNOWLEDGE_ROOT)
        result = pipeline.rebuild_all()
        entries = pipeline.list_indexed_chunks()

        self.assertEqual((result.document_count, result.chunk_count), (10, 14))
        self.assertEqual(len(entries), 14)
        self.assertEqual(len({entry.evidence_id for entry in entries}), 14)
        sample = next(entry for entry in entries if entry.document_id == "seed_wireless_earbuds_troubleshooting")
        self.assertEqual(sample.knowledge_type, KnowledgeType.TROUBLESHOOTING)
        self.assertIsNone(sample.topic)
        self.assertEqual(sample.scope, KnowledgeScope.PRODUCT)
        self.assertEqual(sample.scope_key, "seed_wireless_earbuds")
        self.assertIn("seed", sample.lexical_text)
        self.assertEqual(len(sample.embedding), KNOWLEDGE_EMBEDDING_DIMENSIONS)
        self.assertEqual(
            pipeline.get_indexed_chunk(sample.document_id, sample.chunk_id), sample
        )

    def test_repeated_rebuild_is_idempotent_and_source_deletions_are_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first_path = _write_document(
                root, "doc_first", "# First\n\n## Pairing\n\nBluetooth pairing steps.\n"
            )
            second_path = _write_document(
                root, "doc_second", "# Second\n\n## Charging\n\nCharging steps.\n"
            )
            pipeline = self.pipeline(root)
            first_result = pipeline.rebuild_all()
            first_ids = {entry.evidence_id for entry in pipeline.list_indexed_chunks()}
            second_result = pipeline.rebuild_all()
            self.assertEqual(first_result.chunk_count, 2)
            self.assertEqual(second_result.chunk_count, 2)
            self.assertEqual(
                {entry.evidence_id for entry in pipeline.list_indexed_chunks()}, first_ids
            )

            second_path.unlink()
            rebuilt = pipeline.rebuild_all()
            self.assertEqual(rebuilt.document_count, 1)
            self.assertEqual(rebuilt.chunk_count, 1)
            self.assertEqual(
                {entry.evidence_id for entry in pipeline.list_indexed_chunks()},
                {"doc_first:pairing"},
            )
            self.assertIsNone(pipeline.get_indexed_chunk("doc_second", "charging"))
            self.assertTrue(first_path.exists())

    def test_empty_source_clears_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_document(root, "to_remove", "# Keep until removed\n\nBody.\n")
            pipeline = self.pipeline(root)
            pipeline.rebuild_all()
            (root / "to_remove.md").unlink()

            result = pipeline.rebuild_all()

        self.assertEqual((result.document_count, result.chunk_count), (0, 0))
        self.assertEqual(pipeline.list_indexed_chunks(), [])

    def test_embedding_failure_includes_exact_chunk_and_preserves_previous_index(self):
        pipeline = self.pipeline(KNOWLEDGE_ROOT)
        pipeline.rebuild_all()
        previous_entries = pipeline.list_indexed_chunks()
        expected = KnowledgeService(KNOWLEDGE_ROOT).build_chunks(
            KnowledgeService(KNOWLEDGE_ROOT).load_documents()
        )[1]

        class FailingProvider:
            dimensions = KNOWLEDGE_EMBEDDING_DIMENSIONS

            def embed_text(self, text):
                raise AssertionError("batch entry point expected")

            def embed_batch(self, texts):
                raise EmbeddingProviderError("provider item failed", item_index=1)

        failing = self.pipeline(KNOWLEDGE_ROOT, FailingProvider())
        with self.assertRaisesRegex(
            KnowledgeIndexBuildError,
            f"{expected.document_id}.*{expected.chunk_id}.*provider item failed",
        ):
            failing.rebuild_all()
        self.assertEqual(failing.list_indexed_chunks(), previous_entries)

    def test_bad_markdown_does_not_replace_previous_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad_path = root / "broken.md"
            _write_document(root, "good_doc", "# Good\n\nGood body.\n")
            pipeline = self.pipeline(root)
            pipeline.rebuild_all()
            previous_entries = pipeline.list_indexed_chunks()
            bad_path.write_text("# missing front matter\n", encoding="utf-8")

            with self.assertRaises(KnowledgeDocumentLoadError):
                pipeline.rebuild_all()

        self.assertEqual(pipeline.list_indexed_chunks(), previous_entries)

    def test_invalid_embedding_vector_has_identity_context_and_does_not_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_document(root, "short_vector", "# Short vector\n\nText.\n")
            pipeline = self.pipeline(root)

            class ShortVectorProvider:
                dimensions = KNOWLEDGE_EMBEDDING_DIMENSIONS

                def embed_text(self, text):
                    return []

                def embed_batch(self, texts):
                    return [[0.0] * (KNOWLEDGE_EMBEDDING_DIMENSIONS - 1)]

            with self.assertRaisesRegex(
                KnowledgeIndexBuildError,
                f"short_vector.*{KNOWLEDGE_EMBEDDING_DIMENSIONS} values",
            ):
                self.pipeline(root, ShortVectorProvider()).rebuild_all()
            self.assertEqual(pipeline.list_indexed_chunks(), [])

    def test_repository_write_failure_rolls_back_delete_and_partial_insert(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_document(root, "rollback_doc", "# Rollback\n\nBody.\n")
            pipeline = self.pipeline(root)
            pipeline.rebuild_all()
            original = pipeline.list_indexed_chunks()
            duplicate_batch = [original[0], original[0]]

            with self.assertRaises(KnowledgeIndexPersistenceError):
                self.repository.replace_all(duplicate_batch)

        self.assertEqual(pipeline.list_indexed_chunks(), original)

    def test_fake_embeddings_are_deterministic_and_lexicalizer_handles_chinese(self):
        provider = DeterministicEmbeddingProvider()
        vector_a = provider.embed_text("左耳无声 Bluetooth SN123")
        vector_b = provider.embed_text("左耳无声 Bluetooth SN123")
        vector_c = provider.embed_text("无法充电")
        self.assertEqual(vector_a, vector_b)
        self.assertNotEqual(vector_a, vector_c)
        self.assertEqual(len(vector_a), KNOWLEDGE_EMBEDDING_DIMENSIONS)
        terms = lexicalize_text("左耳无声 Bluetooth SN123")
        for term in ("左耳", "耳无", "bluetooth", "sn123"):
            self.assertIn(term, terms.split())

    def test_embedding_dimension_is_shared_by_provider_configuration(self):
        deterministic_settings = Settings(
            _env_file=None,
            postgres_password="unused-test-password",
            afterflow_embedding_dimension=1024,
            knowledge_embedding_provider="deterministic",
        )
        deterministic = create_embedding_provider(deterministic_settings)
        self.assertIsInstance(deterministic, DeterministicEmbeddingProvider)
        self.assertEqual(deterministic.dimensions, 1024)
        self.assertEqual(len(deterministic.embed_text("test")), 1024)

        http_settings = Settings(
            _env_file=None,
            postgres_password="unused-test-password",
            afterflow_embedding_dimension=1024,
            knowledge_embedding_provider="http",
            knowledge_embedding_base_url="http://127.0.0.1:1234/v1",
            knowledge_embedding_model="text-embedding-qwen3-embedding-0.6b",
        )
        http_provider = create_embedding_provider(http_settings)
        self.assertIsInstance(http_provider, HTTPCompatibleEmbeddingProvider)
        self.assertEqual(http_provider.endpoint, "http://127.0.0.1:1234/v1/embeddings")
        self.assertEqual(http_provider.dimensions, 1024)

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                return False

            def read(self):
                return json.dumps({"data": [{
                    "index": 0, "embedding": [0.125] * 1024,
                }]}).encode("utf-8")

        with patch(
            "app.services.knowledge_embeddings.urllib.request.urlopen",
            return_value=FakeResponse(),
        ) as request_mock:
            vectors = http_provider.embed_batch(["offline provider test"])
        payload = json.loads(request_mock.call_args.args[0].data)
        self.assertEqual(payload["dimensions"], 1024)
        self.assertEqual(len(vectors[0]), 1024)

    def test_http_provider_can_be_selected_from_configuration_without_network(self):
        settings = Settings(
            _env_file=None,
            postgres_password="unused-test-password",
            knowledge_embedding_provider="http",
            knowledge_embedding_base_url="https://embedding.example/v1",
            knowledge_embedding_api_key=SecretStr("test-token"),
            knowledge_embedding_model="test-embed-v1",
        )
        provider = create_embedding_provider(settings)
        self.assertIsInstance(provider, HTTPCompatibleEmbeddingProvider)
        self.assertEqual(provider.endpoint, "https://embedding.example/v1/embeddings")
        self.assertEqual(provider.model, "test-embed-v1")
        self.assertEqual(provider.api_key.get_secret_value(), "test-token")

    def test_http_provider_orders_batch_response_by_index(self):
        provider = HTTPCompatibleEmbeddingProvider(
            base_url="https://embedding.example/v1",
            model="test-embed-v1",
        )
        low = [0.1] * KNOWLEDGE_EMBEDDING_DIMENSIONS
        high = [0.9] * KNOWLEDGE_EMBEDDING_DIMENSIONS

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, traceback):
                return False

            def read(self):
                return json.dumps({"data": [
                    {"index": 1, "embedding": high},
                    {"index": 0, "embedding": low},
                ]}).encode("utf-8")

        with patch("app.services.knowledge_embeddings.urllib.request.urlopen", return_value=FakeResponse()):
            vectors = provider.embed_batch(["first", "second"])
        self.assertEqual((vectors[0][0], vectors[1][0]), (0.1, 0.9))

    def test_vector_type_compiles_cosine_top_k_ordering_for_postgresql(self):
        statement = select(KnowledgeChunkIndex).order_by(
            KnowledgeChunkIndex.embedding.cosine_distance(
                [0.0] * KNOWLEDGE_EMBEDDING_DIMENSIONS
            )
        ).limit(5)
        compiled = str(statement.compile(dialect=postgresql.dialect()))
        self.assertIn("<=>", compiled)
        self.assertIn("LIMIT", compiled)

    def test_legacy_index_table_gets_title_column_before_rebuild(self):
        legacy_engine = create_engine("sqlite+pysqlite:///:memory:")
        try:
            with legacy_engine.begin() as connection:
                connection.exec_driver_sql(
                    "CREATE TABLE knowledge_chunk_indexes "
                    "(document_id VARCHAR(255), chunk_id VARCHAR(255))"
                )
                connection.exec_driver_sql(
                    "INSERT INTO knowledge_chunk_indexes VALUES ('legacy_doc', 'legacy_chunk')"
                )
                upgrade_legacy_schema(connection)
                columns = {
                    column["name"]
                    for column in inspect(connection).get_columns("knowledge_chunk_indexes")
                }
                self.assertIn("title", columns)
                title = connection.exec_driver_sql(
                    "SELECT title FROM knowledge_chunk_indexes"
                ).scalar_one()
                self.assertEqual(title, "")
        finally:
            legacy_engine.dispose()

    def test_missing_pgvector_extension_is_reported_explicitly(self):
        connection = Mock()
        connection.dialect.name = "postgresql"
        connection.execute.side_effect = RuntimeError("extension unavailable")
        with self.assertRaisesRegex(RuntimeError, "requires the PostgreSQL pgvector extension"):
            ensure_pgvector_extension(connection)

    def test_vector_type_round_trips_through_sqlite_index_table(self):
        pipeline = self.pipeline(KNOWLEDGE_ROOT)
        pipeline.rebuild_all()
        metadata = inspect(self.engine)
        self.assertIn("knowledge_chunk_indexes", metadata.get_table_names())
        entry = pipeline.list_indexed_chunks()[0]
        self.assertEqual(len(entry.embedding), KNOWLEDGE_EMBEDDING_DIMENSIONS)
        self.assertTrue(entry.lexical_text)


if __name__ == "__main__":
    unittest.main()
