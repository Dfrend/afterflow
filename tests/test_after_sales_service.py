import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import (
    AfterSalesCase,
    AfterSalesStatus,
    AfterSalesType,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    User,
    WarrantyProvider,
)
from app.core.exceptions import BusinessRuleViolation, DuplicateRequest, ResourceNotFound
from app.repositories.after_sales import AfterSalesRepository
from app.schemas.after_sales import EligibilityDecision, WarrantyPeriodStatus
from app.services.after_sales import AfterSalesService
from app.services.orders import OrderService
from app.services.products import ProductService
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.schemas.after_sales import AfterSalesCaseCreate


class AfterSalesEligibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)
        self.now = datetime(2026, 9, 22, 12, tzinfo=timezone.utc)
        self.user_id, self.product_id = self._create_owner_and_product()

    def tearDown(self) -> None:
        self.engine.dispose()

    def _create_owner_and_product(self) -> tuple[int, int]:
        with self.session_factory() as db:
            user = User(name="Eligibility Test User")
            product = Product(
                name="Test Product",
                category="Test",
                price=Decimal("100.00"),
            )
            db.add_all([user, product])
            db.flush()
            result = (user.id, product.id)
            db.commit()
            return result

    def _create_order_item(
        self,
        *,
        status: OrderStatus,
        delivered_at: datetime | None,
        case_status: AfterSalesStatus | None = None,
        warranty_months: int | None = 12,
        warranty_provider: WarrantyProvider | None = WarrantyProvider.BRAND,
        store_key: str | None = None,
    ) -> int:
        with self.session_factory() as db:
            user = db.get(User, self.user_id)
            product = db.get(Product, self.product_id)
            order = Order(
                user=user,
                status=status,
                total_amount=Decimal("100.00"),
                delivered_at=delivered_at,
            )
            item = OrderItem(
                order=order,
                product=product,
                quantity=1,
                unit_price=Decimal("100.00"),
                warranty_provider=(
                    WarrantyProvider.NONE if warranty_months == 0
                    else warranty_provider
                ),
                warranty_months=warranty_months,
                store_key=store_key,
            )
            db.add(order)
            db.flush()
            if case_status is not None:
                db.add(
                    AfterSalesCase(
                        user_id=self.user_id,
                        order_item_id=item.id,
                        type=AfterSalesType.RETURN_REFUND,
                        reason="Existing test case",
                        status=case_status,
                        refund_amount=Decimal("100.00"),
                    )
                )
            db.flush()
            item_id = item.id
            db.commit()
            return item_id

    @staticmethod
    def _service(db) -> AfterSalesService:
        return AfterSalesService(
            AfterSalesRepository(db),
            OrderService(OrderRepository(db)),
            ProductService(ProductRepository(db)),
        )

    def _check_result(
        self,
        order_item_id: int,
        *,
        after_sales_type: AfterSalesType = AfterSalesType.RETURN_REFUND,
        checked_at: datetime | None = None,
    ):
        with self.session_factory() as db:
            result = self._service(db).check_eligibility(
                user_id=self.user_id,
                order_item_id=order_item_id,
                after_sales_type=after_sales_type,
                now=checked_at if checked_at is not None else self.now,
            )
            self.assertTrue(result.reason.strip())
            return result

    def _check(
        self,
        order_item_id: int,
        after_sales_type: AfterSalesType = AfterSalesType.RETURN_REFUND,
    ) -> EligibilityDecision:
        return self._check_result(
            order_item_id,
            after_sales_type=after_sales_type,
        ).decision

    def test_not_delivered_order_is_denied(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.SHIPPED,
            delivered_at=None,
        )

        self.assertEqual(self._check(item_id), EligibilityDecision.DENY)

    def test_all_ordinary_types_are_allowed_within_seven_days(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=6, hours=23),
        )

        for case_type in (
            AfterSalesType.REFUND,
            AfterSalesType.EXCHANGE,
            AfterSalesType.RETURN_REFUND,
        ):
            with self.subTest(case_type=case_type):
                self.assertEqual(
                    self._check(item_id, case_type),
                    EligibilityDecision.ALLOW,
                )

    def test_exactly_seven_days_is_inclusive(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=7),
        )

        self.assertEqual(self._check(item_id), EligibilityDecision.ALLOW)

    def test_ordinary_case_beyond_seven_days_requires_manual_review(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.COMPLETED,
            delivered_at=self.now - timedelta(days=7, microseconds=1),
        )

        self.assertEqual(self._check(item_id), EligibilityDecision.MANUAL_REVIEW)

    def test_existing_pending_or_completed_case_blocks_duplicate(self) -> None:
        for case_status in (AfterSalesStatus.PENDING, AfterSalesStatus.COMPLETED):
            with self.subTest(case_status=case_status):
                item_id = self._create_order_item(
                    status=OrderStatus.DELIVERED,
                    delivered_at=self.now - timedelta(days=1),
                    case_status=case_status,
                )

                self.assertEqual(self._check(item_id), EligibilityDecision.DENY)

    def test_missing_order_item_is_denied_with_reason(self) -> None:
        with self.session_factory() as db:
            result = self._service(db).check_eligibility(
                user_id=self.user_id,
                order_item_id=999999,
                now=self.now,
            )

        self.assertEqual(result.decision, EligibilityDecision.DENY)
        self.assertIn("不存在", result.reason)

    def test_missing_related_order_is_denied(self) -> None:
        class MissingOrderRepository:
            @staticmethod
            def get_order_item(order_item_id: int):
                return SimpleNamespace(id=123, order_id=456, product_id=789)

            @staticmethod
            def list_cases_for_order_item(order_item_id: int):
                return []

        class MissingOrderService:
            @staticmethod
            def get_user_order(order_id: int, user_id: int):
                raise ResourceNotFound("订单不存在", code="ORDER_NOT_FOUND")

        result = AfterSalesService(
            MissingOrderRepository(),
            MissingOrderService(),
            ProductService(ProductRepository(None)),
        ).check_eligibility(
            user_id=self.user_id,
            order_item_id=123,
            now=self.now,
        )

        self.assertEqual(result.decision, EligibilityDecision.DENY)
        self.assertIn("订单不存在", result.reason)

    def test_item_owned_by_another_user_is_denied(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=1),
        )
        with self.session_factory() as db:
            another_user = User(name="Another User")
            db.add(another_user)
            db.flush()
            result = self._service(db).check_eligibility(
                user_id=another_user.id,
                order_item_id=item_id,
                now=self.now,
            )

        self.assertEqual(result.decision, EligibilityDecision.DENY)
        self.assertIn("无权", result.reason)

    def test_warranty_status_is_not_exposed_to_another_user(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=1),
        )
        with self.session_factory() as db:
            another_user = User(name="Warranty Stranger")
            db.add(another_user)
            db.flush()
            result = self._service(db).check_eligibility(
                user_id=another_user.id,
                order_item_id=item_id,
                after_sales_type=AfterSalesType.WARRANTY_SERVICE,
                now=self.now,
            )
        self.assertEqual(result.decision, EligibilityDecision.DENY)
        self.assertEqual(result.warranty_period_status, WarrantyPeriodStatus.UNKNOWN)
        self.assertIsNone(result.warranty_expires_at)

    def test_rejected_case_does_not_block_new_eligibility_check(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=1),
            case_status=AfterSalesStatus.REJECTED,
        )

        self.assertEqual(self._check(item_id), EligibilityDecision.ALLOW)

    def test_warranty_inside_base_period_is_allowed_without_fault_details(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=90),
            warranty_months=12,
        )

        result = self._check_result(
            item_id,
            after_sales_type=AfterSalesType.WARRANTY_SERVICE,
        )
        self.assertEqual(result.decision, EligibilityDecision.ALLOW)
        self.assertIn("故障范围", result.reason)
        self.assertEqual(result.warranty_period_status, WarrantyPeriodStatus.ACTIVE)
        self.assertEqual(result.warranty_expires_at, datetime(2027, 6, 24, 12, tzinfo=timezone.utc))

    def test_store_warranty_uses_order_item_facts(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=30),
            warranty_provider=WarrantyProvider.STORE,
            warranty_months=12,
            store_key="verified_demo_store",
        )
        with self.session_factory() as db:
            item = self._service(db).order_service.get_user_order_item(item_id, self.user_id)
            self.assertEqual(item.store_key, "verified_demo_store")
            self.assertEqual(item.warranty_provider, WarrantyProvider.STORE)
            self.assertEqual(item.warranty_months, 12)
        self.assertEqual(
            self._check(item_id, AfterSalesType.WARRANTY_SERVICE),
            EligibilityDecision.ALLOW,
        )

    def test_warranty_at_exact_expiration_is_denied(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.COMPLETED,
            delivered_at=self.now - timedelta(days=365),
            warranty_months=12,
        )

        result = self._check_result(
            item_id,
            after_sales_type=AfterSalesType.WARRANTY_SERVICE,
        )
        self.assertEqual(result.decision, EligibilityDecision.DENY)
        self.assertIn("到期", result.reason)
        self.assertEqual(result.warranty_period_status, WarrantyPeriodStatus.EXPIRED)
        self.assertEqual(result.warranty_expires_at, self.now)

    def test_warranty_uses_calendar_months_and_excludes_expiration_instant(self) -> None:
        delivered_at = datetime(2024, 1, 31, 12, tzinfo=timezone.utc)
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=delivered_at,
            warranty_months=1,
        )

        just_before_expiry = self._check_result(
            item_id,
            after_sales_type=AfterSalesType.WARRANTY_SERVICE,
            checked_at=datetime(2024, 2, 29, 11, 59, 59, 999999, tzinfo=timezone.utc),
        )
        at_expiry = self._check_result(
            item_id,
            after_sales_type=AfterSalesType.WARRANTY_SERVICE,
            checked_at=datetime(2024, 2, 29, 12, tzinfo=timezone.utc),
        )

        self.assertEqual(just_before_expiry.decision, EligibilityDecision.ALLOW)
        self.assertEqual(at_expiry.decision, EligibilityDecision.DENY)
        self.assertEqual(just_before_expiry.warranty_period_status, WarrantyPeriodStatus.ACTIVE)
        self.assertEqual(at_expiry.warranty_period_status, WarrantyPeriodStatus.EXPIRED)
        self.assertEqual(at_expiry.warranty_expires_at, datetime(2024, 2, 29, 12, tzinfo=timezone.utc))

    def test_warranty_expired_before_check_is_denied(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=366),
            warranty_months=12,
        )

        self.assertEqual(
            self._check(item_id, AfterSalesType.WARRANTY_SERVICE),
            EligibilityDecision.DENY,
        )

    def test_cancelled_warranty_order_is_denied(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.CANCELLED,
            delivered_at=None,
        )
        result = self._check_result(item_id, after_sales_type=AfterSalesType.WARRANTY_SERVICE)
        self.assertEqual(result.decision, EligibilityDecision.DENY)
        self.assertEqual(result.warranty_period_status, WarrantyPeriodStatus.UNKNOWN)
        self.assertIsNone(result.warranty_expires_at)

    def test_missing_warranty_period_requires_manual_review(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=30),
            warranty_months=None,
        )

        result = self._check_result(
            item_id,
            after_sales_type=AfterSalesType.WARRANTY_SERVICE,
        )
        self.assertEqual(result.decision, EligibilityDecision.MANUAL_REVIEW)
        self.assertIn("未记录", result.reason)
        self.assertEqual(result.warranty_period_status, WarrantyPeriodStatus.UNKNOWN)
        self.assertIsNone(result.warranty_expires_at)

    def test_zero_month_warranty_is_denied(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=1),
            warranty_months=0,
        )

        result = self._check_result(item_id, after_sales_type=AfterSalesType.WARRANTY_SERVICE)
        self.assertEqual(result.decision, EligibilityDecision.DENY)
        self.assertEqual(result.warranty_period_status, WarrantyPeriodStatus.EXPIRED)
        self.assertEqual(result.warranty_expires_at, self.now - timedelta(days=1))

    def test_fault_description_is_not_eligibility_input(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=30),
            warranty_months=12,
        )

        import inspect

        self.assertNotIn("issue_description", inspect.signature(AfterSalesService.check_eligibility).parameters)
        self.assertEqual(
            self._check(item_id, AfterSalesType.WARRANTY_SERVICE),
            EligibilityDecision.ALLOW,
        )

    def test_missing_delivery_timestamp_requires_manual_review_for_warranty(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=None,
            warranty_months=12,
        )

        self.assertEqual(
            self._check(item_id, AfterSalesType.WARRANTY_SERVICE),
            EligibilityDecision.MANUAL_REVIEW,
        )

    def test_unknown_warranty_provider_requires_manual_review(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=30),
            warranty_months=12,
            warranty_provider=None,
        )
        result = self._check_result(
            item_id,
            after_sales_type=AfterSalesType.WARRANTY_SERVICE,
        )
        self.assertEqual(result.decision, EligibilityDecision.MANUAL_REVIEW)
        self.assertEqual(result.warranty_period_status, WarrantyPeriodStatus.UNKNOWN)

    def test_effective_existing_case_blocks_warranty_application(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=30),
            case_status=AfterSalesStatus.PROCESSING,
            warranty_months=12,
        )

        result = self._check_result(
            item_id,
            after_sales_type=AfterSalesType.WARRANTY_SERVICE,
        )
        self.assertEqual(result.decision, EligibilityDecision.DENY)
        self.assertIn("重复", result.reason)
        self.assertEqual(result.warranty_period_status, WarrantyPeriodStatus.ACTIVE)
        self.assertIsNotNone(result.warranty_expires_at)

    def test_non_warranty_types_remain_supported(self) -> None:
        item_id = self._create_order_item(
            status=OrderStatus.DELIVERED,
            delivered_at=self.now - timedelta(days=1),
        )
        for case_type in (
            AfterSalesType.REFUND,
            AfterSalesType.EXCHANGE,
            AfterSalesType.RETURN_REFUND,
        ):
            with self.subTest(case_type=case_type):
                self.assertEqual(
                    self._check(item_id, case_type),
                    EligibilityDecision.ALLOW,
                )

    def test_warranty_creation_requires_allow_and_leaves_resolution_unset(self) -> None:
        allowed = self._create_order_item(status=OrderStatus.DELIVERED, delivered_at=self.now - timedelta(days=1))
        manual = self._create_order_item(status=OrderStatus.DELIVERED, delivered_at=None)
        denied = self._create_order_item(status=OrderStatus.SHIPPED, delivered_at=None)
        with self.session_factory() as db:
            service = self._service(db)
            case = service.create_warranty_case(self.user_id, allowed, "故障报修")
            self.assertEqual(case.type, AfterSalesType.WARRANTY_SERVICE)
            self.assertEqual(case.status, AfterSalesStatus.PENDING)
            self.assertIsNone(case.warranty_resolution)
            with self.assertRaises(DuplicateRequest):
                service.create_warranty_case(self.user_id, allowed, "重复报修")
            for item_id in (manual, denied):
                with self.subTest(item_id=item_id), self.assertRaises(BusinessRuleViolation):
                    service.create_warranty_case(self.user_id, item_id, "故障报修")
            self.assertEqual(db.query(AfterSalesCase).count(), 1)

    def test_self_service_rejects_warranty_even_if_request_is_bypassed(self) -> None:
        item_id = self._create_order_item(status=OrderStatus.DELIVERED, delivered_at=self.now - timedelta(days=1))
        request = AfterSalesCaseCreate.model_construct(order_item_id=item_id, after_sales_type=AfterSalesType.WARRANTY_SERVICE, reason="故障")
        with self.session_factory() as db:
            with self.assertRaises(BusinessRuleViolation):
                self._service(db).create_self_service_case(self.user_id, request)
            self.assertEqual(db.query(AfterSalesCase).count(), 0)


if __name__ == "__main__":
    unittest.main()
