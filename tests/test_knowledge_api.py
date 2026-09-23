import unittest

from fastapi.testclient import TestClient

from app.main import app


class KnowledgeApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    def test_list_supports_type_and_brand_filters(self) -> None:
        response = self.client.get(
            "/knowledge",
            params={"type": "WARRANTY_POLICY", "brand": "Xiaomi"},
        )

        self.assertEqual(response.status_code, 200, response.text)
        documents = response.json()
        self.assertTrue(documents)
        self.assertTrue(all(item["type"] == "WARRANTY_POLICY" for item in documents))
        self.assertTrue(all(item["brand"] == "Xiaomi" for item in documents))

    def test_list_supports_all_metadata_filters_together(self) -> None:
        response = self.client.get(
            "/knowledge",
            params={
                "type": "WARRANTY_POLICY",
                "scope": "PRODUCT",
                "category": "Electronics",
                "brand": "Xiaomi",
                "product_id": 2,
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        documents = response.json()
        self.assertEqual(
            [item["id"] for item in documents],
            ["seed_wireless_earbuds_warranty_policy"],
        )

    def test_detail_returns_metadata_content_and_source_path(self) -> None:
        response = self.client.get("/knowledge/seed_wireless_earbuds_manual")

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["scope"], "PRODUCT")
        self.assertEqual(body["product_id"], 2)
        self.assertIn("配对", body["content"])
        self.assertEqual(
            body["source_path"],
            "products/seed_wireless_earbuds/manual.md",
        )

    def test_missing_document_returns_not_found(self) -> None:
        response = self.client.get("/knowledge/no-such-document")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.json()["error"]["code"],
            "KNOWLEDGE_DOCUMENT_NOT_FOUND",
        )

    def test_product_id_must_be_positive(self) -> None:
        response = self.client.get("/knowledge", params={"product_id": 0})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
