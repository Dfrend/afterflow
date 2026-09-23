import asyncio
import json
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Order, OrderItem, OrderStatus, Product, User


class OrderApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)

        with self.session_factory() as db:
            alice = User(name="Alice")
            bob = User(name="Bob")
            product = Product(
                name="Keyboard",
                brand="Keychron",
                model="K8 Pro",
                category="Electronics",
                price=100,
                warranty_months=24,
            )
            db.add_all([alice, bob, product])
            db.flush()

            self.alice_id = alice.id
            self.alice_order_id = self._add_order(db, alice, product)
            self.bob_id = bob.id
            self.bob_order_id = self._add_order(db, bob, product)
            db.commit()

        def override_get_db():
            with self.session_factory() as db:
                yield db

        self.original_overrides = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = override_get_db

    @staticmethod
    def _add_order(db, user: User, product: Product) -> int:
        order = Order(
            user=user,
            status=OrderStatus.PENDING_PAYMENT,
            total_amount=100,
        )
        order.items.append(
            OrderItem(product=product, quantity=1, unit_price=100),
        )
        db.add(order)
        db.flush()
        return order.id

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(self.original_overrides)
        self.engine.dispose()

    @staticmethod
    async def _request(path: str, user_id: int | None = None) -> tuple[int, dict | list]:
        request_sent = False
        messages = []
        headers = []
        if user_id is not None:
            headers.append((b"x-user-id", str(user_id).encode()))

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
            "headers": headers,
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        await app(scope, receive, send)
        status_code = next(
            message["status"] for message in messages if message["type"] == "http.response.start"
        )
        body = b"".join(
            message.get("body", b"")
            for message in messages
            if message["type"] == "http.response.body"
        )
        return status_code, json.loads(body)

    def request(self, path: str, user_id: int | None = None) -> tuple[int, dict | list]:
        return asyncio.run(self._request(path, user_id))

    def test_list_returns_only_current_users_orders_and_items(self) -> None:
        status_code, body = self.request("/orders", self.alice_id)

        self.assertEqual(status_code, 200)
        self.assertEqual([order["id"] for order in body], [self.alice_order_id])
        self.assertEqual(body[0]["items"][0]["product"]["name"], "Keyboard")

    def test_detail_returns_order_with_items(self) -> None:
        status_code, body = self.request(
            f"/orders/{self.alice_order_id}",
            self.alice_id,
        )

        self.assertEqual(status_code, 200)
        self.assertEqual(body["id"], self.alice_order_id)
        self.assertEqual(body["items"][0]["quantity"], 1)
        self.assertEqual(
            body["items"][0]["product"],
            {
                "id": 1,
                "name": "Keyboard",
                "brand": "Keychron",
                "model": "K8 Pro",
                "category": "Electronics",
                "warranty_months": 24,
            },
        )

    def test_other_users_order_is_forbidden(self) -> None:
        status_code, body = self.request(
            f"/orders/{self.bob_order_id}",
            self.alice_id,
        )

        self.assertEqual(status_code, 403)
        self.assertEqual(body["error"]["code"], "ORDER_ACCESS_DENIED")

    def test_missing_order_is_not_found(self) -> None:
        status_code, body = self.request("/orders/999999", self.alice_id)

        self.assertEqual(status_code, 404)
        self.assertEqual(body["error"]["code"], "ORDER_NOT_FOUND")

    def test_missing_current_user_is_unauthorized(self) -> None:
        status_code, body = self.request("/orders")

        self.assertEqual(status_code, 401)
        self.assertEqual(body["error"]["code"], "AUTHENTICATION_REQUIRED")


if __name__ == "__main__":
    unittest.main()
