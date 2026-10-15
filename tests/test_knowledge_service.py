import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.exceptions import ResourceNotFound
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.services.knowledge import KnowledgeDocumentLoadError, KnowledgeService

ROOT = Path(__file__).resolve().parents[1] / "knowledge"
PRODUCT_KEY = "seed_wireless_earbuds"


class KnowledgeServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = KnowledgeService(ROOT)

    def test_loads_all_nine_documents_with_stable_metadata(self):
        docs = self.service.list_documents()
        self.assertEqual(len(docs), 10)
        self.assertTrue(all(doc.scope_key and doc.knowledge_type for doc in docs))
        self.assertEqual(
            {doc.scope_key for doc in docs if doc.scope == KnowledgeScope.PRODUCT},
            {PRODUCT_KEY},
        )

    def test_get_document_preserves_id_and_new_type(self):
        doc = self.service.get_document("general_seven_day_return")
        self.assertEqual(doc.knowledge_type, KnowledgeType.POLICY)
        self.assertEqual(doc.topic, "RETURN")
        self.assertEqual(doc.scope, KnowledgeScope.PLATFORM)
        self.assertEqual(doc.scope_key, "afterflow")
        self.assertEqual(doc.source_path, "general/seven_day_return.md")

    def test_list_documents_filters_new_metadata(self):
        troubleshooting = self.service.list_documents(
            knowledge_type=KnowledgeType.TROUBLESHOOTING,
            scope=KnowledgeScope.PRODUCT,
            scope_key=PRODUCT_KEY,
        )
        self.assertEqual(
            [document.id for document in troubleshooting],
            ["seed_wireless_earbuds_troubleshooting"],
        )
        policy = self.service.list_documents(
            knowledge_type=KnowledgeType.POLICY,
            topic="WARRANTY",
            scope=KnowledgeScope.PLATFORM,
            scope_key="afterflow",
        )
        self.assertEqual([document.id for document in policy], ["general_warranty_policy"])
        self.assertEqual(len(self.service.list_documents(scope_key=PRODUCT_KEY)), 3)

    def test_related_knowledge_uses_stable_scope_keys(self):
        docs = self.service.get_related_knowledge(scope_keys={
            KnowledgeScope.PLATFORM: "afterflow",
            KnowledgeScope.CATEGORY: "electronics",
            KnowledgeScope.BRAND: "xiaomi",
            KnowledgeScope.PRODUCT: PRODUCT_KEY,
        })
        self.assertEqual({doc.id for doc in docs}, {
            "general_seven_day_return", "general_warranty_policy",
            "electronics_warranty_policy_example", "xiaomi_warranty_policy_example",
            "seed_wireless_earbuds_warranty_policy", "seed_wireless_earbuds_manual",
            "seed_wireless_earbuds_troubleshooting",
        })

    def test_related_knowledge_filters_by_topic(self):
        docs = self.service.get_related_knowledge(
            scope_keys={KnowledgeScope.PLATFORM: "afterflow"},
            knowledge_type=KnowledgeType.POLICY,
            topic="WARRANTY",
        )
        self.assertEqual([doc.id for doc in docs], ["general_warranty_policy"])

    def test_related_knowledge_order_is_for_display_only(self):
        docs = self.service.get_related_knowledge(scope_keys={
            KnowledgeScope.PLATFORM: "afterflow",
            KnowledgeScope.CATEGORY: "electronics",
            KnowledgeScope.BRAND: "xiaomi",
            KnowledgeScope.PRODUCT: PRODUCT_KEY,
        })
        self.assertEqual(
            [(doc.scope, doc.id) for doc in docs],
            [
                (KnowledgeScope.PLATFORM, "general_seven_day_return"),
                (KnowledgeScope.PLATFORM, "general_warranty_policy"),
                (KnowledgeScope.CATEGORY, "electronics_warranty_policy_example"),
                (KnowledgeScope.BRAND, "xiaomi_warranty_policy_example"),
                (KnowledgeScope.PRODUCT, "seed_wireless_earbuds_manual"),
                (KnowledgeScope.PRODUCT, "seed_wireless_earbuds_troubleshooting"),
                (KnowledgeScope.PRODUCT, "seed_wireless_earbuds_warranty_policy"),
            ],
        )

    def test_platform_scope_key_is_also_exact(self):
        docs = self.service.get_related_knowledge(
            scope_keys={KnowledgeScope.PLATFORM: "another_platform"}
        )
        self.assertEqual(docs, [])

    def test_store_scope_exact_match(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "store.md").write_text(
                "---\nid: store_info\ntitle: Store\nknowledge_type: SERVICE_INFO\n"
                "scope: STORE\nscope_key: verified_demo_store\n---\nBody\n",
                encoding="utf-8",
            )
            docs = KnowledgeService(root).get_related_knowledge(
                scope_keys={KnowledgeScope.STORE: "verified_demo_store"}
            )
            self.assertEqual([doc.id for doc in docs], ["store_info"])

    def test_unknown_scope_type_and_legacy_identity_fail(self):
        for frontmatter, expected in (
            ("knowledge_type: FAQ\nscope: GENERAL\nscope_key: old", "invalid scope"),
            ("knowledge_type: UNKNOWN\nscope: PLATFORM\nscope_key: afterflow", "invalid knowledge_type"),
            ("knowledge_type: FAQ\nscope: PRODUCT\nscope_key: legacy\ntype: FAQ\nproduct_id: 2", "unsupported metadata"),
        ):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "bad.md").write_text(
                    f"---\nid: bad\ntitle: Bad\n{frontmatter}\n---\nBody\n",
                    encoding="utf-8",
                )
                with self.assertRaisesRegex(KnowledgeDocumentLoadError, expected) as raised:
                    KnowledgeService(root)
                self.assertIn("bad.md", str(raised.exception))
                self.assertIn("document_id='bad'", str(raised.exception))

    def test_missing_front_matter_fails_loudly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bad.md").write_text("# No metadata\n", encoding="utf-8")
            with self.assertRaisesRegex(KnowledgeDocumentLoadError, "front matter"):
                KnowledgeService(root)

    def test_duplicate_ids_fail_loudly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            metadata = "id: duplicate\ntitle: Same\nknowledge_type: FAQ\nscope: PLATFORM\nscope_key: afterflow"
            for name in ("first.md", "second.md"):
                (root / name).write_text(f"---\n{metadata}\n---\nBody\n", encoding="utf-8")
            with self.assertRaisesRegex(KnowledgeDocumentLoadError, "duplicate document_id"):
                KnowledgeService(root)

    def test_missing_id_raises_not_found(self):
        with self.assertRaises(ResourceNotFound):
            self.service.get_document("not_found")

    def test_markdown_errors_fail_loudly(self):
        with patch("app.services.knowledge.MarkdownIt") as parser:
            parser.return_value.render.side_effect = ValueError("parser rejected body")
            with self.assertRaisesRegex(KnowledgeDocumentLoadError, "invalid Markdown content"):
                KnowledgeService(ROOT)



def _write_knowledge(root: Path, document_id: str, body: str, *, version: str | None = None) -> None:
    version_line = f"version: {version}\n" if version is not None else ""
    content = (
        "---\n"
        f"id: {document_id}\n"
        "title: Test document\n"
        "knowledge_type: FAQ\n"
        "scope: PLATFORM\n"
        "scope_key: afterflow\n"
        f"{version_line}"
        "---\n"
        f"{body}"
    )
    (root / f"{document_id}.md").write_text(content, encoding="utf-8")


class KnowledgeChunkPipelineTests(unittest.TestCase):
    def test_existing_knowledge_documents_build_stable_chunks_repeatedly(self):
        first = KnowledgeService(ROOT)
        second = KnowledgeService(ROOT)
        first_identity = [
            (chunk.evidence_id, chunk.heading, chunk.content, chunk.source_path)
            for chunk in first.list_chunks()
        ]
        second_identity = [
            (chunk.evidence_id, chunk.heading, chunk.content, chunk.source_path)
            for chunk in second.list_chunks()
        ]
        self.assertEqual(len(first.list_documents()), 10)
        self.assertEqual(first_identity, second_identity)
        self.assertEqual(len({chunk.evidence_id for chunk in first.list_chunks()}), 14)
        self.assertEqual(
            len({chunk.evidence_id for chunk in first.list_chunks()}),
            len(first.list_chunks()),
        )

    def test_document_has_explicit_identity_and_optional_version(self):
        document = self.service_document("versioned_doc", "# Heading\n\nBody\n", version="v2")
        self.assertEqual(document.document_id, "versioned_doc")
        self.assertEqual(document.id, document.document_id)
        self.assertEqual(document.version, "v2")
        self.assertEqual(document.source_path, "versioned_doc.md")
        self.assertEqual(document.knowledge_type, KnowledgeType.FAQ)
        self.assertEqual(document.scope, KnowledgeScope.PLATFORM)
        self.assertEqual(document.scope_key, "afterflow")

    def test_h2_sections_keep_heading_body_and_nested_headings_together(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_knowledge(
                root,
                "sections",
                "# Document title\n\n## Left ear\n\nLeft body.\n\n### Detail\n\nNested detail.\n\n## Charging\n\nCharge body.\n",
            )
            chunks = KnowledgeService(root).list_chunks()
        self.assertEqual([chunk.heading for chunk in chunks], ["Left ear", "Charging"])
        self.assertEqual([chunk.chunk_id for chunk in chunks], ["left_ear", "charging"])
        self.assertIn("Left body.", chunks[0].content)
        self.assertIn("### Detail", chunks[0].content)
        self.assertIn("Nested detail.", chunks[0].content)
        self.assertNotIn("## Left ear", chunks[0].content)
        self.assertIn("Charge body.", chunks[1].content)

    def test_explicit_heading_slug_survives_heading_and_neighbor_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_knowledge(
                root,
                "explicit",
                "# Document\n\n## Old heading {#stable_section}\n\nBody one.\n\n## Other\n\nOther body.\n",
            )
            first = KnowledgeService(root).list_chunks()
            _write_knowledge(
                root,
                "explicit",
                "# Document\n\n## Renamed heading {#stable_section}\n\nBody two.\n\n## Inserted\n\nNew body.\n\n## Other\n\nOther body.\n",
            )
            second = KnowledgeService(root).list_chunks()
        self.assertEqual(first[0].chunk_id, "stable_section")
        self.assertEqual(second[0].chunk_id, "stable_section")
        self.assertEqual(next(chunk.chunk_id for chunk in second if chunk.heading == "Other"), "other")

    def test_duplicate_headings_get_local_deterministic_suffixes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_knowledge(
                root,
                "duplicates",
                "# Document\n\n## Repeated heading\n\nFirst.\n\n## Repeated heading\n\nSecond.\n",
            )
            chunks = KnowledgeService(root).list_chunks()
        self.assertEqual([chunk.chunk_id for chunk in chunks], ["repeated_heading", "repeated_heading_2"])

    def test_chinese_heading_slug_is_stable(self):
        heading = "\u5de6\u8033\u65e0\u58f0"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_knowledge(root, "chinese", f"# Document\n\n## {heading}\n\nBody.\n")
            first = KnowledgeService(root).list_chunks()[0]
            second = KnowledgeService(root).list_chunks()[0]
        self.assertEqual(first.chunk_id, heading)
        self.assertEqual(first.evidence_id, f"chinese:{heading}")
        self.assertEqual(first.evidence_id, second.evidence_id)

    def test_empty_sections_are_skipped_without_swallowing_next_section(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_knowledge(
                root,
                "empty_section",
                "# Document\n\n## Empty section\n\n## Populated\n\nKeep me.\n",
            )
            chunks = KnowledgeService(root).list_chunks()
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].heading, "Populated")
        self.assertEqual(chunks[0].content, "Keep me.")

    def test_chunk_builder_rejects_duplicate_document_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_knowledge(root, "duplicate_document", "# Document\n\nBody.\n")
            document = KnowledgeService(root).get_document("duplicate_document")
            with self.assertRaisesRegex(
                KnowledgeDocumentLoadError,
                r"duplicate_document\.md \[document_id='duplicate_document'\]: duplicate document_id",
            ):
                KnowledgeService(root).build_chunks([document, document])

    def test_same_local_chunk_id_is_valid_in_different_documents(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for document_id in ("first_doc", "second_doc"):
                _write_knowledge(root, document_id, "# Document\n\n## Shared heading\n\nBody.\n")
            chunks = KnowledgeService(root).list_chunks()
        self.assertEqual([chunk.chunk_id for chunk in chunks], ["shared_heading", "shared_heading"])
        self.assertEqual(
            {chunk.evidence_id for chunk in chunks},
            {"first_doc:shared_heading", "second_doc:shared_heading"},
        )

    def test_duplicate_explicit_chunk_id_fails_with_document_context(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_knowledge(
                root,
                "bad_chunks",
                "# Document\n\n## First {#same_id}\n\nFirst.\n\n## Second {#same_id}\n\nSecond.\n",
            )
            with self.assertRaisesRegex(
                KnowledgeDocumentLoadError,
                r"bad_chunks\.md \[document_id='bad_chunks'\]: duplicate explicit chunk_id",
            ):
                KnowledgeService(root)

    @staticmethod
    def service_document(document_id: str, body: str, *, version: str | None = None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_knowledge(root, document_id, body, version=version)
            return KnowledgeService(root).get_document(document_id)


if __name__ == "__main__":
    unittest.main()
