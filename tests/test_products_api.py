import asyncio
import json
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.core.exceptions import ResourceNotFound
from app.main import app
from app.models import Product
from app.repositories.products import ProductRepository
from app.services.products import ProductService


class ProductApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)

        with self.session_factory() as db:
            product = Product(
                name="Seed Wireless Earbuds",
                brand="Xiaomi",
                model="Redmi Buds 5 Pro",
                category="Electronics",
                price=199.90,
                knowledge_key="seed_wireless_earbuds",
            )
            db.add(product)
            db.commit()
            self.product_id = product.id

        def override_get_db():
            with self.session_factory() as db:
                yield db

        self.original_overrides = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = override_get_db

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(self.original_overrides)
        self.engine.dispose()

    @staticmethod
    async def _request(path: str) -> tuple[int, dict]:
        request_sent = False
        messages = []

        async def receive():
            nonlocal request_sent
            if not request_sent:
                request_sent = True
                return {"type": "http.request", "body": b"", "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        await app(scope, receive, send)
        status_code = next(
            message["status"]
            for message in messages
            if message["type"] == "http.response.start"
        )
        body = b"".join(
            message.get("body", b"")
            for message in messages
            if message["type"] == "http.response.body"
        )
        return status_code, json.loads(body)

    def request(self, path: str) -> tuple[int, dict]:
        return asyncio.run(self._request(path))

    def test_product_detail_returns_public_product_fields(self) -> None:
        status_code, body = self.request(f"/products/{self.product_id}")

        self.assertEqual(status_code, 200)
        self.assertEqual(
            {key: body[key] for key in (
                "name",
                "brand",
                "model",
                "category",
                "knowledge_key",
            )},
            {
                "name": "Seed Wireless Earbuds",
                "brand": "Xiaomi",
                "model": "Redmi Buds 5 Pro",
                "category": "Electronics",
                "knowledge_key": "seed_wireless_earbuds",
            },
        )
        self.assertNotIn("price", body)

    def test_missing_product_returns_404(self) -> None:
        status_code, body = self.request("/products/999999")

        self.assertEqual(status_code, 404)
        self.assertEqual(body["error"]["code"], "PRODUCT_NOT_FOUND")

    def test_product_service_returns_entity_and_raises_for_missing_id(self) -> None:
        with self.session_factory() as db:
            service = ProductService(ProductRepository(db))
            product = service.get_product(self.product_id)
            self.assertEqual(product.brand, "Xiaomi")
            self.assertEqual(product.knowledge_key, "seed_wireless_earbuds")
            with self.assertRaises(ResourceNotFound):
                service.get_product(999999)


if __name__ == "__main__":
    unittest.main()
