import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.exceptions import ResourceNotFound
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.services.knowledge import (
    KnowledgeDocumentLoadError,
    KnowledgeService,
)


KNOWLEDGE_ROOT = Path(__file__).resolve().parents[1] / "knowledge"
SEED_EARBUDS_ID = 2


class KnowledgeServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = KnowledgeService(KNOWLEDGE_ROOT)

    def test_get_by_id_returns_markdown_and_metadata(self) -> None:
        document = self.service.get_document("general_seven_day_return")

        self.assertEqual(document.title, "七天退换申请参考规则")
        self.assertEqual(document.type, KnowledgeType.RETURN_POLICY)
        self.assertEqual(document.scope, KnowledgeScope.GENERAL)
        self.assertIn("七个自然日", document.content)
        self.assertEqual(document.source_path, "general/seven_day_return.md")

    def test_filter_by_type(self) -> None:
        documents = self.service.list_documents(type=KnowledgeType.TROUBLESHOOTING)
        self.assertEqual(
            [document.id for document in documents],
            ["seed_wireless_earbuds_troubleshooting"],
        )
        content = documents[0].content
        self.assertIn("单侧无声或单侧断连", content)
        self.assertIn("无法充电", content)
        self.assertIn("无法配对或频繁断连", content)

    def test_filter_by_category(self) -> None:
        documents = self.service.list_documents(category="Electronics")
        self.assertTrue(documents)
        self.assertTrue(all(document.category == "Electronics" for document in documents))
        self.assertIn(
            "electronics_warranty_policy_example",
            {document.id for document in documents},
        )

    def test_filter_by_brand(self) -> None:
        documents = self.service.list_documents(brand="Xiaomi")
        self.assertTrue(documents)
        self.assertTrue(all(document.brand == "Xiaomi" for document in documents))

    def test_filter_by_product_id(self) -> None:
        documents = self.service.list_documents(product_id=SEED_EARBUDS_ID)
        self.assertEqual(
            {document.id for document in documents},
            {
                "seed_wireless_earbuds_warranty_policy",
                "seed_wireless_earbuds_manual",
                "seed_wireless_earbuds_troubleshooting",
            },
        )

    def test_filter_by_scope(self) -> None:
        documents = self.service.list_documents(scope=KnowledgeScope.GENERAL)
        self.assertEqual(len(documents), 2)
        self.assertTrue(all(document.scope == KnowledgeScope.GENERAL for document in documents))

    def test_related_knowledge_includes_all_matching_scope_levels(self) -> None:
        documents = self.service.get_related_knowledge(
            category="Electronics",
            brand="Xiaomi",
            product_id=SEED_EARBUDS_ID,
        )

        self.assertEqual(
            {document.id for document in documents},
            {
                "general_seven_day_return",
                "general_warranty_policy",
                "electronics_warranty_policy_example",
                "xiaomi_warranty_policy_example",
                "seed_wireless_earbuds_warranty_policy",
                "seed_wireless_earbuds_manual",
                "seed_wireless_earbuds_troubleshooting",
            },
        )
        self.assertEqual(
            [document.scope for document in documents],
            sorted(
                (document.scope for document in documents),
                key=lambda scope: {
                    KnowledgeScope.GENERAL: 0,
                    KnowledgeScope.CATEGORY: 1,
                    KnowledgeScope.BRAND: 2,
                    KnowledgeScope.PRODUCT: 3,
                }[scope],
            ),
        )

    def test_related_knowledge_can_be_restricted_by_type(self) -> None:
        documents = self.service.get_related_knowledge(
            category="Electronics",
            brand="Xiaomi",
            product_id=SEED_EARBUDS_ID,
            type=KnowledgeType.WARRANTY_POLICY,
        )
        self.assertTrue(documents)
        self.assertTrue(
            all(document.type == KnowledgeType.WARRANTY_POLICY for document in documents)
        )

    def test_missing_id_raises_not_found(self) -> None:
        with self.assertRaises(ResourceNotFound):
            self.service.get_document("does_not_exist")

    def test_invalid_scope_metadata_fails_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "bad.md").write_text(
                "---\nid: bad_category\ntitle: Bad\ntype: FAQ\nscope: CATEGORY\n---\nBody\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(KnowledgeDocumentLoadError, "requires category"):
                KnowledgeService(root)

    def test_invalid_type_metadata_fails_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "bad.md").write_text(
                "---\nid: bad_type\ntitle: Bad\ntype: UNKNOWN\nscope: GENERAL\n---\nBody\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(KnowledgeDocumentLoadError, "invalid type"):
                KnowledgeService(root)

    def test_duplicate_ids_fail_loudly_with_both_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "first.md").write_text(
                "---\nid: duplicate\ntitle: First\ntype: FAQ\nscope: GENERAL\n---\nFirst body\n",
                encoding="utf-8",
            )
            (root / "second.md").write_text(
                "---\nid: duplicate\ntitle: Second\ntype: FAQ\nscope: GENERAL\n---\nSecond body\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(KnowledgeDocumentLoadError, "Duplicate knowledge id"):
                KnowledgeService(root)

    def test_missing_front_matter_fails_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "bad.md").write_text("# No metadata\n", encoding="utf-8")
            with self.assertRaisesRegex(KnowledgeDocumentLoadError, "front matter"):
                KnowledgeService(root)

    def test_markdown_parser_errors_fail_loudly(self) -> None:
        with patch("app.services.knowledge.MarkdownIt") as parser_factory:
            parser_factory.return_value.render.side_effect = ValueError(
                "parser rejected body"
            )
            with self.assertRaisesRegex(
                KnowledgeDocumentLoadError,
                "invalid Markdown content",
            ):
                KnowledgeService(KNOWLEDGE_ROOT)


if __name__ == "__main__":
    unittest.main()
