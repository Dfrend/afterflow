import json
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from app.agent.tools import ToolContext, ToolRegistry, ToolSideEffect
from app.agent.tools.builtin import register_read_only_tools
from app.core.exceptions import PermissionDenied, ResourceNotFound
from app.models import AfterSalesStatus, AfterSalesType, OrderStatus
from app.schemas.after_sales import EligibilityDecision, EligibilityResult, WarrantyPeriodStatus
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.services.after_sales import AfterSalesService
from app.services.knowledge import KnowledgeDocument, KnowledgeService
from app.services.orders import OrderService
from app.services.products import ProductService


class ReadOnlyToolsTests(unittest.TestCase):
    def setUp(self):
        self.orders = Mock(spec=OrderService)
        self.products = Mock(spec=ProductService)
        self.after_sales = Mock(spec=AfterSalesService)
        self.knowledge = Mock(spec=KnowledgeService)
        self.registry = ToolRegistry()
        register_read_only_tools(
            self.registry,
            order_service=self.orders,
            product_service=self.products,
            after_sales_service=self.after_sales,
            knowledge_service=self.knowledge,
        )
        self.context = ToolContext(user_id=7, conversation_id=40)
        now = datetime(2026, 9, 24, 12, tzinfo=timezone.utc)
        self.product = SimpleNamespace(
            id=3, name="Headset", brand="Brand", model="H1", category="Audio",
            price=Decimal("80.50"), warranty_months=12,
        )
        item = SimpleNamespace(
            id=21, product_id=3, quantity=2, unit_price=Decimal("80.50"), product=self.product,
        )
        self.order = SimpleNamespace(
            id=10, user_id=7, status=OrderStatus.DELIVERED,
            total_amount=Decimal("161.00"), created_at=now, paid_at=now,
            shipped_at=now, delivered_at=now, items=[item],
        )
        self.case = SimpleNamespace(
            id=30, user_id=7, order_item_id=21, type=AfterSalesType.RETURN_REFUND,
            reason="Not needed", status=AfterSalesStatus.PENDING,
            refund_amount=Decimal("80.50"), warranty_resolution=None,
            created_at=now, updated_at=now, order_item=item,
        )
        self.document = KnowledgeDocument(
            id="manual-1", title="Manual", type=KnowledgeType.PRODUCT_MANUAL,
            scope=KnowledgeScope.PRODUCT, category=None, brand=None, product_id=3,
            content="Reset instructions", source_path="manual.md",
        )
        self.orders.list_user_orders.return_value = [self.order]
        self.orders.get_user_order.return_value = self.order
        self.products.get_product.return_value = self.product
        self.after_sales.list_user_cases.return_value = [self.case]
        self.after_sales.get_user_case.return_value = self.case
        self.after_sales.check_eligibility.return_value = EligibilityResult(
            decision=EligibilityDecision.MANUAL_REVIEW, reason="Service decision",
            warranty_period_status=WarrantyPeriodStatus.ACTIVE,
            warranty_expires_at=datetime(2027, 9, 24, 12, tzinfo=timezone.utc),
        )
        self.knowledge.get_related_knowledge.return_value = [self.document]

    def test_registration_definitions_and_read_only_metadata(self):
        names = {definition.name for definition in self.registry.list_definitions()}
        self.assertEqual(names, {
            "list_user_orders", "get_order", "get_product", "list_after_sales_cases",
            "get_after_sales_case", "check_after_sales_eligibility", "get_related_knowledge",
        })
        for name in names:
            tool = self.registry.get(name)
            self.assertEqual(tool.side_effect, ToolSideEffect.READ_ONLY)
            self.assertFalse(tool.requires_confirmation)
            self.assertFalse(tool.terminal_on_success)
            self.assertEqual(set(tool.definition().model_dump()), {"name", "description", "input_schema"})
            self.assertNotIn("user_id", tool.input_schema.get("properties", {}))

    def test_each_tool_returns_json_and_calls_service(self):
        cases = (
            ("list_user_orders", {}, self.orders.list_user_orders, (7,)),
            ("get_order", {"order_id": 10}, self.orders.get_user_order, (10, 7)),
            ("get_product", {"product_id": 3}, self.products.get_product, (3,)),
            ("list_after_sales_cases", {}, self.after_sales.list_user_cases, (7,)),
            ("get_after_sales_case", {"case_id": 30}, self.after_sales.get_user_case, (30, 7)),
            ("check_after_sales_eligibility", {"order_item_id": 21, "after_sales_type": "WARRANTY_SERVICE"},
             self.after_sales.check_eligibility, (7, 21, AfterSalesType.WARRANTY_SERVICE)),
            ("get_related_knowledge", {"product_id": 3, "knowledge_type": "PRODUCT_MANUAL"},
             self.products.get_product, (3,)),
        )
        for name, args, service_method, expected_args in cases:
            with self.subTest(tool=name):
                service_method.reset_mock()
                result = self.registry.execute(name, self.context, args)
                self.assertTrue(result.success)
                json.dumps(result.model_dump(exclude_none=True), allow_nan=False)
                service_method.assert_called_with(*expected_args)
                self.assertNotIn("user_id", result.data if isinstance(result.data, dict) else {})
        self.knowledge.get_related_knowledge.assert_called_with(
            category="Audio", brand="Brand", product_id=3, type=KnowledgeType.PRODUCT_MANUAL,
        )
        self.assertEqual(self.registry.execute("get_order", self.context, {"order_id": 10}).data["total_amount"], "161.00")
        self.assertEqual(self.registry.execute("get_product", self.context, {"product_id": 3}).data["price"], "80.50")

    def test_each_tool_rejects_bad_arguments(self):
        invalid = (
            ("list_user_orders", {"order_id": 1}),
            ("get_order", {"order_id": 0}),
            ("get_product", {"product_id": "3"}),
            ("list_after_sales_cases", {"case_id": 30}),
            ("get_after_sales_case", {"case_id": -1}),
            ("check_after_sales_eligibility", {"order_item_id": 21, "after_sales_type": "INVALID"}),
            ("get_related_knowledge", {"knowledge_type": "INVALID"}),
        )
        for name, args in invalid:
            with self.subTest(tool=name):
                result = self.registry.execute(name, self.context, args)
                self.assertEqual(result.error.code, "TOOL_ARGUMENTS_INVALID")
                self.assertEqual(self.registry.execute(name, self.context, {**args, "user_id": 999}).error.code,
                                 "TOOL_ARGUMENTS_INVALID")

    def test_llm_cannot_supply_identity_or_product_metadata(self):
        valid = (
            ("list_user_orders", {}),
            ("get_order", {"order_id": 10}),
            ("get_product", {"product_id": 3}),
            ("list_after_sales_cases", {}),
            ("get_after_sales_case", {"case_id": 30}),
            ("check_after_sales_eligibility", {"order_item_id": 21, "after_sales_type": "REFUND"}),
            ("get_related_knowledge", {"product_id": 3}),
        )
        for name, args in valid:
            with self.subTest(tool=name):
                self.assertEqual(
                    self.registry.execute(name, self.context, {**args, "user_id": 999}).error.code,
                    "TOOL_ARGUMENTS_INVALID",
                )
        for field in ("brand", "category"):
            self.assertEqual(
                self.registry.execute("get_related_knowledge", self.context,
                                      {"product_id": 3, field: "untrusted"}).error.code,
                "TOOL_ARGUMENTS_INVALID",
            )
        self.orders.list_user_orders.assert_not_called()
        self.orders.get_user_order.assert_not_called()
        self.after_sales.check_eligibility.assert_not_called()
        self.knowledge.get_related_knowledge.assert_not_called()

    def test_each_tool_converts_service_business_exception(self):
        cases = (
            ("list_user_orders", {}, self.orders.list_user_orders),
            ("get_order", {"order_id": 10}, self.orders.get_user_order),
            ("get_product", {"product_id": 3}, self.products.get_product),
            ("list_after_sales_cases", {}, self.after_sales.list_user_cases),
            ("get_after_sales_case", {"case_id": 30}, self.after_sales.get_user_case),
            ("check_after_sales_eligibility", {"order_item_id": 21, "after_sales_type": "REFUND"},
             self.after_sales.check_eligibility),
            ("get_related_knowledge", {"product_id": 3}, self.products.get_product),
        )
        for name, args, method in cases:
            with self.subTest(tool=name):
                method.side_effect = ResourceNotFound("Missing", code="TEST_NOT_FOUND")
                try:
                    result = self.registry.execute(name, self.context, args)
                    self.assertFalse(result.success)
                    self.assertEqual(result.error.code, "TEST_NOT_FOUND")
                    json.dumps(result.model_dump(exclude_none=True))
                finally:
                    method.side_effect = None
        self.orders.get_user_order.side_effect = PermissionDenied("Forbidden", code="ORDER_ACCESS_DENIED")
        self.assertEqual(self.registry.execute("get_order", self.context, {"order_id": 10}).error.code,
                         "ORDER_ACCESS_DENIED")

    def test_eligibility_uses_service_result_without_recalculation(self):
        result = self.registry.execute("check_after_sales_eligibility", self.context, {
            "order_item_id": 21, "after_sales_type": "WARRANTY_SERVICE"
        })
        self.assertEqual(result.data, {
            "warranty_period_status": "ACTIVE",
            "warranty_expires_at": "2027-09-24T12:00:00+00:00",
            "application_eligibility": "MANUAL_REVIEW",
            "application_reason": "Service decision",
        })
        self.after_sales.check_eligibility.assert_called_once_with(7, 21, AfterSalesType.WARRANTY_SERVICE)

    def test_knowledge_without_product_uses_only_general_filters(self):
        result = self.registry.execute("get_related_knowledge", self.context, {})
        self.assertTrue(result.success)
        self.products.get_product.assert_not_called()
        self.knowledge.get_related_knowledge.assert_called_once_with(
            category=None, brand=None, product_id=None, type=None,
        )
