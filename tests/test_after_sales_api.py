import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    AfterSalesCase,
    AfterSalesStatus,
    AfterSalesType,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    User,
    WarrantyResolution,
    WarrantyProvider,
)


class AfterSalesCreationApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)
        (
            self.owner_id,
            self.other_user_id,
            self.other_user_item_id,
            self.product_id,
        ) = self._seed_records()

        def override_get_db():
            with self.session_factory() as db:
                yield db

        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        self.engine.dispose()

    def _seed_records(self) -> tuple[int, int, int, int]:
        now = datetime.now(timezone.utc)
        with self.session_factory() as db:
            owner = User(name="After-sales API owner")
            other_user = User(name="Other user")
            product = Product(
                name="Test headset",
                category="Electronics",
                price=Decimal("80.00"),
            )
            db.add_all([owner, other_user, product])
            db.flush()

            delivered_order = Order(
                user_id=owner.id,
                status=OrderStatus.DELIVERED,
                total_amount=Decimal("80.00"),
                delivered_at=now - timedelta(days=1),
            )
            undelivered_order = Order(
                user_id=owner.id,
                status=OrderStatus.SHIPPED,
                total_amount=Decimal("80.00"),
            )
            other_order = Order(
                user_id=other_user.id,
                status=OrderStatus.DELIVERED,
                total_amount=Decimal("80.00"),
                delivered_at=now - timedelta(days=1),
            )
            db.add_all([delivered_order, undelivered_order, other_order])
            db.flush()

            owner_item = OrderItem(
                order_id=delivered_order.id,
                product_id=product.id,
                quantity=1,
                unit_price=Decimal("80.00"),
                warranty_provider=WarrantyProvider.BRAND,
                warranty_months=12,
            )
            undelivered_item = OrderItem(
                order_id=undelivered_order.id,
                product_id=product.id,
                quantity=1,
                unit_price=Decimal("80.00"),
                warranty_provider=WarrantyProvider.BRAND,
                warranty_months=12,
            )
            other_item = OrderItem(
                order_id=other_order.id,
                product_id=product.id,
                quantity=1,
                unit_price=Decimal("80.00"),
                warranty_provider=WarrantyProvider.BRAND,
                warranty_months=12,
            )
            db.add_all([owner_item, undelivered_item, other_item])
            db.commit()
            self.owner_item_id = owner_item.id
            self.undelivered_item_id = undelivered_item.id
            return owner.id, other_user.id, other_item.id, product.id

    def _post(self, item_id: int, case_type: AfterSalesType = AfterSalesType.RETURN_REFUND):
        return self.client.post(
            "/after-sales",
            headers={"X-User-Id": str(self.owner_id)},
            json={
                "order_item_id": item_id,
                "after_sales_type": case_type.value,
                "reason": "耳机出现充电问题",
            },
        )

    def _add_existing_case(
        self,
        item_id: int,
        case_status: AfterSalesStatus,
        *,
        user_id: int | None = None,
    ) -> int:
        with self.session_factory() as db:
            case = AfterSalesCase(
                    user_id=user_id if user_id is not None else self.owner_id,
                    order_item_id=item_id,
                    type=AfterSalesType.RETURN_REFUND,
                    reason="Historical case",
                    status=case_status,
                )
            db.add(case)
            db.commit()
            return case.id

    def test_creates_each_eligible_ordinary_type(self) -> None:
        for case_type in (AfterSalesType.REFUND, AfterSalesType.EXCHANGE, AfterSalesType.RETURN_REFUND):
            with self.subTest(case_type=case_type):
                response = self._post(self.owner_item_id, case_type)
                self.assertEqual(response.status_code, 201, response.text)
                self.assertEqual(response.json()["type"], case_type.value)
                self.assertEqual(response.json()["status"], "PENDING")
                self.assertIsNone(response.json()["warranty_resolution"])
                with self.session_factory() as db:
                    saved = db.scalar(select(AfterSalesCase))
                    self.assertEqual(saved.order_item_id, self.owner_item_id)
                    db.delete(saved)
                    db.commit()

    def test_rejects_warranty_type_without_creating_case(self) -> None:
        response = self._post(self.owner_item_id, AfterSalesType.WARRANTY_SERVICE)
        self.assertEqual(response.status_code, 422)
        with self.session_factory() as db:
            self.assertIsNone(db.scalar(select(AfterSalesCase.id)))
        schema = self.client.get("/openapi.json").json()
        request_schema = schema["components"]["schemas"]["AfterSalesCaseCreate"]
        allowed = request_schema["properties"]["after_sales_type"]["enum"]
        self.assertEqual(allowed, ["REFUND", "EXCHANGE", "RETURN_REFUND"])

    def test_rejects_another_users_order_item(self) -> None:
        response = self._post(self.other_user_item_id)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["code"], "ORDER_ACCESS_DENIED")

    def test_missing_order_item_returns_not_found(self) -> None:
        response = self._post(999999)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "ORDER_ITEM_NOT_FOUND")

    def test_missing_order_returns_not_found(self) -> None:
        with self.session_factory() as db:
            item = OrderItem(
                order_id=999999,
                product_id=self.product_id,
                quantity=1,
                unit_price=Decimal("80.00"),
                warranty_provider=WarrantyProvider.BRAND,
                warranty_months=12,
            )
            db.add(item)
            db.commit()
            item_id = item.id

        response = self._post(item_id)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "ORDER_NOT_FOUND")

    def test_missing_product_returns_not_found(self) -> None:
        with self.session_factory() as db:
            order = Order(
                user_id=self.owner_id,
                status=OrderStatus.DELIVERED,
                total_amount=Decimal("80.00"),
                delivered_at=datetime.now(timezone.utc) - timedelta(days=1),
            )
            db.add(order)
            db.flush()
            item = OrderItem(
                order_id=order.id,
                product_id=999999,
                quantity=1,
                unit_price=Decimal("80.00"),
                warranty_provider=WarrantyProvider.BRAND,
                warranty_months=12,
            )
            db.add(item)
            db.commit()
            item_id = item.id

        response = self._post(item_id)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "PRODUCT_NOT_FOUND")

    def test_denied_eligibility_does_not_create_case(self) -> None:
        response = self._post(self.undelivered_item_id)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(set(response.json()), {"error"})
        self.assertEqual(
            set(response.json()["error"]),
            {"code", "message", "details"},
        )
        self.assertEqual(
            response.json()["error"]["code"],
            "AFTER_SALES_NOT_ELIGIBLE",
        )
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(AfterSalesCase.id)), None)

    def test_manual_review_is_created_as_pending(self) -> None:
        with self.session_factory() as db:
            order = db.get(OrderItem, self.owner_item_id).order
            order.delivered_at = datetime.now(timezone.utc) - timedelta(days=10)
            db.commit()

        response = self._post(self.owner_item_id)
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["status"], "PENDING")

    def test_effective_existing_case_is_conflict(self) -> None:
        self._add_existing_case(self.owner_item_id, AfterSalesStatus.PROCESSING)

        response = self._post(self.owner_item_id)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["error"]["code"],
            "DUPLICATE_AFTER_SALES_CASE",
        )

    def test_cancelled_historical_case_does_not_block_reapplication(self) -> None:
        self._add_existing_case(self.owner_item_id, AfterSalesStatus.CANCELLED)

        response = self._post(self.owner_item_id)
        self.assertEqual(response.status_code, 201, response.text)
        with self.session_factory() as db:
            cases = db.scalars(
                select(AfterSalesCase).where(
                    AfterSalesCase.order_item_id == self.owner_item_id
                )
            ).all()
            self.assertEqual(len(cases), 2)

    def test_list_returns_only_current_users_cases_with_product_details(self) -> None:
        older_case_id = self._add_existing_case(
            self.owner_item_id,
            AfterSalesStatus.CANCELLED,
        )
        newer_case_id = self._add_existing_case(
            self.undelivered_item_id,
            AfterSalesStatus.REJECTED,
        )
        other_case_id = self._add_existing_case(
            self.other_user_item_id,
            AfterSalesStatus.CANCELLED,
            user_id=self.other_user_id,
        )
        with self.session_factory() as db:
            db.get(AfterSalesCase, older_case_id).type = AfterSalesType.WARRANTY_SERVICE
            db.get(AfterSalesCase, older_case_id).created_at = datetime(
                2025, 1, 1, tzinfo=timezone.utc
            )
            db.get(AfterSalesCase, older_case_id).warranty_resolution = WarrantyResolution.REPAIR
            db.get(AfterSalesCase, newer_case_id).created_at = datetime(
                2025, 1, 2, tzinfo=timezone.utc
            )
            db.commit()

        response = self.client.get(
            "/after-sales",
            headers={"X-User-Id": str(self.owner_id)},
        )

        self.assertEqual(response.status_code, 200, response.text)
        results = response.json()
        self.assertEqual([case["id"] for case in results], [newer_case_id, older_case_id])
        self.assertNotIn(other_case_id, [case["id"] for case in results])
        self.assertEqual(results[0]["order_item"]["product"]["name"], "Test headset")
        self.assertIn("created_at", results[0])
        self.assertEqual(results[1]["warranty_resolution"], "REPAIR")

    def test_detail_returns_order_item_product_and_case_fields(self) -> None:
        case_id = self._add_existing_case(
            self.owner_item_id,
            AfterSalesStatus.PROCESSING,
        )

        response = self.client.get(
            f"/after-sales/{case_id}",
            headers={"X-User-Id": str(self.owner_id)},
        )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["id"], case_id)
        self.assertEqual(body["order_item_id"], self.owner_item_id)
        self.assertEqual(body["order_item"]["product"]["name"], "Test headset")
        self.assertEqual(body["order_item"]["quantity"], 1)
        self.assertIn("created_at", body)
        self.assertIn("updated_at", body)
        self.assertIsNone(body["warranty_resolution"])

    def test_user_cannot_read_another_users_case(self) -> None:
        case_id = self._add_existing_case(
            self.other_user_item_id,
            AfterSalesStatus.CANCELLED,
            user_id=self.other_user_id,
        )

        response = self.client.get(
            f"/after-sales/{case_id}",
            headers={"X-User-Id": str(self.owner_id)},
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["error"]["code"],
            "AFTER_SALES_CASE_ACCESS_DENIED",
        )

    def test_missing_case_returns_not_found(self) -> None:
        response = self.client.get(
            "/after-sales/999999",
            headers={"X-User-Id": str(self.owner_id)},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.json()["error"]["code"],
            "AFTER_SALES_CASE_NOT_FOUND",
        )


if __name__ == "__main__":
    unittest.main()
