import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.exceptions import PermissionDenied
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import (
    AfterSalesStatus,
    AfterSalesType,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    User,
    WarrantyProvider,
)
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.schemas.after_sales import AfterSalesCaseCreate, EligibilityDecision
from app.scripts.seed import PRODUCTS, USER_NAMES
from app.services.after_sales import AfterSalesService
from app.services.knowledge import KnowledgeService
from app.services.orders import OrderService
from app.services.products import ProductService


class MinimalAfterSalesAcceptanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.owner_id, self.other_user_id, self.product_id, self.item_ids = (
            self._seed_acceptance_data()
        )

        def override_get_db():
            with self.session_factory() as db:
                yield db

        self.original_overrides = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = override_get_db
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(self.original_overrides)
        self.engine.dispose()

    def _seed_acceptance_data(self) -> tuple[int, int, int, dict[str, int]]:
        with self.session_factory() as db:
            owner = User(name=USER_NAMES["alice"])
            other_user = User(name=USER_NAMES["bob"])
            product = Product(id=2, **PRODUCTS["earbuds"])
            db.add_all([owner, other_user, product])
            db.flush()

            def add_order(
                user: User,
                *,
                status: OrderStatus,
                created_at: datetime,
                paid_at: datetime | None,
                delivered_at: datetime | None,
            ) -> tuple[int, int]:
                order = Order(
                    user=user,
                    status=status,
                    total_amount=Decimal(str(product.price)),
                    created_at=created_at,
                    paid_at=paid_at,
                    delivered_at=delivered_at,
                )
                order.items.append(
                    OrderItem(
                        product=product,
                        quantity=1,
                        unit_price=Decimal(str(product.price)),
                        warranty_provider=WarrantyProvider.BRAND,
                        warranty_months=12,
                    )
                )
                db.add(order)
                db.flush()
                return order.id, order.items[0].id

            _, recent_item_id = add_order(
                owner,
                status=OrderStatus.DELIVERED,
                created_at=self.now - timedelta(days=3),
                paid_at=self.now - timedelta(days=3),
                delivered_at=self.now - timedelta(days=1),
            )
            _, expired_warranty_item_id = add_order(
                owner,
                status=OrderStatus.DELIVERED,
                created_at=self.now - timedelta(days=500),
                paid_at=self.now - timedelta(days=500),
                delivered_at=self.now - timedelta(days=400),
            )
            _, undelivered_item_id = add_order(
                owner,
                status=OrderStatus.SHIPPED,
                created_at=self.now - timedelta(days=2),
                paid_at=self.now - timedelta(days=2),
                delivered_at=None,
            )
            other_order_id, _ = add_order(
                other_user,
                status=OrderStatus.DELIVERED,
                created_at=self.now - timedelta(days=3),
                paid_at=self.now - timedelta(days=3),
                delivered_at=self.now - timedelta(days=1),
            )
            db.commit()
            return (
                owner.id,
                other_user.id,
                product.id,
                {
                    "recent": recent_item_id,
                    "expired_warranty": expired_warranty_item_id,
                    "undelivered": undelivered_item_id,
                    "other_order": other_order_id,
                },
            )

    def _service(self, db) -> AfterSalesService:
        return AfterSalesService(
            AfterSalesRepository(db),
            OrderService(OrderRepository(db)),
            ProductService(ProductRepository(db)),
        )

    def test_seed_user_completes_order_to_after_sales_flow(self) -> None:
        headers = {"X-User-Id": str(self.owner_id)}
        orders_response = self.client.get("/orders", headers=headers)
        self.assertEqual(orders_response.status_code, 200, orders_response.text)
        orders = orders_response.json()
        order = next(
            order
            for order in orders
            if order["items"][0]["id"] == self.item_ids["recent"]
        )
        self.assertEqual(order["status"], OrderStatus.DELIVERED.value)
        self.assertIsNotNone(order["created_at"])
        self.assertIsNotNone(order["paid_at"])
        self.assertIsNotNone(order["delivered_at"])

        order_detail = self.client.get(f"/orders/{order['id']}", headers=headers)
        self.assertEqual(order_detail.status_code, 200, order_detail.text)
        item = order_detail.json()["items"][0]
        self.assertEqual(item["id"], self.item_ids["recent"])

        product_response = self.client.get(f"/products/{item['product_id']}")
        self.assertEqual(product_response.status_code, 200, product_response.text)
        product = product_response.json()
        self.assertEqual(product["name"], PRODUCTS["earbuds"]["name"])
        self.assertEqual(product["brand"], PRODUCTS["earbuds"]["brand"])
        self.assertEqual(product["model"], PRODUCTS["earbuds"]["model"])
        self.assertEqual(product["category"], PRODUCTS["earbuds"]["category"])
        self.assertEqual(product["knowledge_key"], PRODUCTS["earbuds"]["knowledge_key"])
        self.assertEqual(item["warranty_provider"], "BRAND")
        self.assertEqual(item["warranty_months"], 12)

        with self.session_factory() as db:
            service = self._service(db)
            eligibility = service.check_eligibility(
                self.owner_id,
                item["id"],
                AfterSalesType.RETURN_REFUND,
                now=self.now,
            )
            self.assertEqual(eligibility.decision, EligibilityDecision.ALLOW)
            self.assertTrue(eligibility.reason)

        create_response = self.client.post(
            "/after-sales",
            headers=headers,
            json={
                "order_item_id": item["id"],
                "after_sales_type": AfterSalesType.RETURN_REFUND.value,
                "reason": "Seed 耳机在签收期内申请退货退款",
            },
        )
        self.assertEqual(create_response.status_code, 201, create_response.text)
        created = create_response.json()
        self.assertEqual(created["order_item_id"], item["id"])
        self.assertEqual(created["type"], AfterSalesType.RETURN_REFUND.value)
        self.assertEqual(created["status"], AfterSalesStatus.PENDING.value)

        cases_response = self.client.get("/after-sales", headers=headers)
        self.assertEqual(cases_response.status_code, 200, cases_response.text)
        cases = cases_response.json()
        self.assertIn(created["id"], {case["id"] for case in cases})
        listed_case = next(case for case in cases if case["id"] == created["id"])
        self.assertEqual(listed_case["reason"], "Seed 耳机在签收期内申请退货退款")
        self.assertEqual(listed_case["order_item"]["product"]["brand"], product["brand"])
        self.assertIsNotNone(listed_case["created_at"])

        detail_response = self.client.get(
            f"/after-sales/{created['id']}",
            headers=headers,
        )
        self.assertEqual(detail_response.status_code, 200, detail_response.text)
        detail = detail_response.json()
        self.assertEqual(detail["id"], created["id"])
        self.assertEqual(detail["status"], AfterSalesStatus.PENDING.value)
        self.assertEqual(detail["order_item"]["id"], item["id"])

        with self.session_factory() as db:
            service = self._service(db)
            open_cases = service.list_open_cases_for_order_item(
                self.owner_id,
                item["id"],
            )
            self.assertEqual([case.id for case in open_cases], [created["id"]])
            blocked = service.check_eligibility(
                self.owner_id,
                item["id"],
                AfterSalesType.REFUND,
                now=self.now,
            )
            self.assertEqual(blocked.decision, EligibilityDecision.DENY)

        duplicate_response = self.client.post(
            "/after-sales",
            headers=headers,
            json={
                "order_item_id": item["id"],
                "after_sales_type": AfterSalesType.REFUND.value,
                "reason": "重复申请",
            },
        )
        self.assertEqual(duplicate_response.status_code, 409)
        self.assertEqual(
            duplicate_response.json()["error"]["code"],
            "DUPLICATE_AFTER_SALES_CASE",
        )

        other_order_response = self.client.get(
            f"/orders/{self.item_ids['other_order']}",
            headers=headers,
        )
        self.assertEqual(other_order_response.status_code, 403)

    def test_eligibility_types_boundaries_denials_and_related_policy(self) -> None:
        with self.session_factory() as db:
            service = self._service(db)
            for after_sales_type in AfterSalesType:
                with self.subTest(after_sales_type=after_sales_type.value):
                    result = service.check_eligibility(
                        self.owner_id,
                        self.item_ids["recent"],
                        after_sales_type,
                        now=self.now,
                    )
                    self.assertEqual(result.decision, EligibilityDecision.ALLOW)

            old_ordinary = service.check_eligibility(
                self.owner_id,
                self.item_ids["recent"],
                AfterSalesType.REFUND,
                now=self.now + timedelta(days=8),
            )
            self.assertEqual(old_ordinary.decision, EligibilityDecision.MANUAL_REVIEW)

            expired_warranty = service.check_eligibility(
                self.owner_id,
                self.item_ids["expired_warranty"],
                AfterSalesType.WARRANTY_SERVICE,
                now=self.now,
            )
            self.assertEqual(expired_warranty.decision, EligibilityDecision.DENY)

            undelivered = service.check_eligibility(
                self.owner_id,
                self.item_ids["undelivered"],
                AfterSalesType.RETURN_REFUND,
                now=self.now,
            )
            self.assertEqual(undelivered.decision, EligibilityDecision.DENY)

            warranty_allowed = service.check_eligibility(
                self.owner_id,
                self.item_ids["recent"],
                AfterSalesType.WARRANTY_SERVICE,
                now=self.now,
            )
            self.assertEqual(warranty_allowed.decision, EligibilityDecision.ALLOW)

            with self.assertRaises(PermissionDenied):
                service.list_open_cases_for_order_item(
                    self.other_user_id,
                    self.item_ids["recent"],
                )

        knowledge = KnowledgeService()
        from app.schemas.knowledge import KnowledgeScope
        from app.services.knowledge import stable_scope_key
        related = knowledge.get_related_knowledge(
            scope_keys={
                KnowledgeScope.PLATFORM: "afterflow",
                KnowledgeScope.CATEGORY: stable_scope_key(PRODUCTS["earbuds"]["category"]),
                KnowledgeScope.BRAND: stable_scope_key(PRODUCTS["earbuds"]["brand"]),
                KnowledgeScope.PRODUCT: PRODUCTS["earbuds"]["knowledge_key"],
            },
        )
        self.assertEqual(
            {document.scope.value for document in related},
            {"PLATFORM", "CATEGORY", "BRAND", "PRODUCT"},
        )
        self.assertTrue(all(document.content.strip() for document in related))


if __name__ == "__main__":
    unittest.main()
