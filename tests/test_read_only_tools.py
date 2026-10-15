import json
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from app.agent.tools import ToolContext, ToolRegistry, ToolSideEffect
from app.agent.tools.builtin import register_read_only_tools
from app.core.exceptions import PermissionDenied, ResourceNotFound
from app.models import AfterSalesStatus, AfterSalesType, OrderStatus, WarrantyProvider
from app.schemas.after_sales import EligibilityDecision, EligibilityResult, WarrantyPeriodStatus
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.schemas.knowledge_retrieval import KnowledgeScopeFilter, RetrievalMethod
from app.services.after_sales import AfterSalesService
from app.services.knowledge import KnowledgeDocument, KnowledgeService
from app.services.knowledge_models import KnowledgeChunk
from app.services.knowledge_retrieval import KnowledgeRetrievalService
from app.services.orders import OrderService
from app.services.products import ProductService


class ReadOnlyToolsTests(unittest.TestCase):
    def setUp(self):
        self.orders = Mock(spec=OrderService)
        self.products = Mock(spec=ProductService)
        self.after_sales = Mock(spec=AfterSalesService)
        self.knowledge = Mock(spec=KnowledgeService)
        self.retrieval = Mock(spec=KnowledgeRetrievalService)
        self.registry = ToolRegistry()
        register_read_only_tools(
            self.registry,
            order_service=self.orders,
            product_service=self.products,
            after_sales_service=self.after_sales,
            knowledge_service=self.knowledge,
            knowledge_retrieval_service=self.retrieval,
        )
        self.context = ToolContext(user_id=7, conversation_id=40)
        now = datetime(2026, 9, 24, 12, tzinfo=timezone.utc)
        self.product = SimpleNamespace(
            id=3, name="Headset", brand="Brand", model="H1", category="Audio",
            price=Decimal("80.50"), knowledge_key="test_audio_product",
        )
        item = SimpleNamespace(
            id=21, product_id=3, quantity=2, unit_price=Decimal("80.50"), product=self.product,
            store_key="demo_audio_store", warranty_provider=WarrantyProvider.STORE,
            warranty_months=12,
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
            document_id="manual-1", title="Manual", knowledge_type=KnowledgeType.USER_GUIDE,
            topic=None, scope=KnowledgeScope.PRODUCT, scope_key="test_audio_product",
            version=None, content="Reset instructions", source_path="manual.md",
        )
        self.chunk = KnowledgeChunk(
            document_id="manual-1", chunk_id="reset", heading="Reset",
            content="Reset instructions", knowledge_type=KnowledgeType.USER_GUIDE,
            topic=None, scope=KnowledgeScope.PRODUCT, scope_key="test_audio_product",
            source_path="manual.md",
        )
        self.knowledge.build_chunks.return_value = [self.chunk]
        self.orders.list_user_orders.return_value = [self.order]
        self.orders.get_user_order.return_value = self.order
        self.orders.get_user_order_item.return_value = item
        self.products.get_product.return_value = self.product
        self.after_sales.list_user_cases.return_value = [self.case]
        self.after_sales.get_user_case.return_value = self.case
        self.after_sales.check_eligibility.return_value = EligibilityResult(
            decision=EligibilityDecision.MANUAL_REVIEW, reason="Service decision",
            warranty_period_status=WarrantyPeriodStatus.ACTIVE,
            warranty_expires_at=datetime(2027, 9, 24, 12, tzinfo=timezone.utc),
        )
        self.knowledge.get_related_knowledge.return_value = [self.document]
        self.retrieval.search.return_value = SimpleNamespace(results=[SimpleNamespace(
            evidence_id="manual-1:reset", document_id="manual-1", chunk_id="reset",
            title="Manual", heading="Reset", content="Reset instructions",
            knowledge_type=KnowledgeType.USER_GUIDE, topic=None, scope=KnowledgeScope.PRODUCT,
            scope_key="test_audio_product", retrieval_method=RetrievalMethod.HYBRID,
            final_score=0.875,
        )])

    def test_registration_definitions_and_read_only_metadata(self):
        names = {definition.name for definition in self.registry.list_definitions()}
        self.assertEqual(names, {
            "list_user_orders", "get_order", "get_product", "list_after_sales_cases",
            "get_after_sales_case", "check_after_sales_eligibility",
            "get_related_knowledge", "search_knowledge",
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
            ("get_related_knowledge", {"product_id": 3, "knowledge_type": "USER_GUIDE"},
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
            scope_keys={
                KnowledgeScope.PLATFORM: "afterflow",
                KnowledgeScope.CATEGORY: "audio",
                KnowledgeScope.BRAND: "brand",
                KnowledgeScope.PRODUCT: "test_audio_product",
            },
            knowledge_type=KnowledgeType.USER_GUIDE,
            topic=None,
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
        for field in ("brand", "category", "store_key"):
            self.assertEqual(
                self.registry.execute("get_related_knowledge", self.context,
                                      {"product_id": 3, field: "untrusted"}).error.code,
                "TOOL_ARGUMENTS_INVALID",
            )
        self.orders.list_user_orders.assert_not_called()
        self.orders.get_user_order.assert_not_called()
        self.after_sales.check_eligibility.assert_not_called()
        self.knowledge.get_related_knowledge.assert_not_called()
        self.retrieval.search.assert_not_called()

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

    def test_knowledge_without_product_returns_platform_scope(self):
        result = self.registry.execute("get_related_knowledge", self.context, {})
        self.assertTrue(result.success)
        self.products.get_product.assert_not_called()
        self.knowledge.get_related_knowledge.assert_called_once_with(
            scope_keys={KnowledgeScope.PLATFORM: "afterflow"}, knowledge_type=None, topic=None,
        )

    def test_store_knowledge_uses_verified_order_item_key(self):
        result = self.registry.execute("get_related_knowledge", self.context, {
            "order_item_id": 21,
        })
        self.assertTrue(result.success)
        self.orders.get_user_order_item.assert_called_with(21, 7)
        scopes = self.knowledge.get_related_knowledge.call_args.kwargs["scope_keys"]
        self.assertEqual(scopes[KnowledgeScope.STORE], "demo_audio_store")
        self.assertNotIn("store_key", self.registry.get("get_related_knowledge").input_schema["properties"])


    def test_related_knowledge_returns_unified_chunk_evidence(self):
        result = self.registry.execute("get_related_knowledge", self.context, {
            "product_id": 3, "knowledge_type": "USER_GUIDE", "topic": "AUDIO",
        })
        self.assertTrue(result.success)
        self.assertEqual(len(result.data), 1)
        evidence = result.data[0]
        self.assertEqual(len({item["evidence_id"] for item in result.data}), len(result.data))
        self.assertEqual(evidence["evidence_id"], "manual-1:reset")
        self.assertEqual(evidence["document_id"], "manual-1")
        self.assertEqual(evidence["chunk_id"], "reset")
        self.assertEqual(evidence["title"], "Manual")
        self.assertEqual(evidence["retrieval_method"], "METADATA")
        self.assertIsNone(evidence["retrieval_score"])
        self.knowledge.get_related_knowledge.assert_called_with(
            scope_keys={
                KnowledgeScope.PLATFORM: "afterflow",
                KnowledgeScope.CATEGORY: "audio",
                KnowledgeScope.BRAND: "brand",
                KnowledgeScope.PRODUCT: "test_audio_product",
            },
            knowledge_type=KnowledgeType.USER_GUIDE,
            topic="AUDIO",
        )

    def test_search_knowledge_uses_verified_scopes_and_returns_evidence(self):
        context = ToolContext(
            user_id=7,
            conversation_id=40,
            trusted_knowledge_scopes=(
                KnowledgeScopeFilter(scope=KnowledgeScope.PRODUCT, scope_key="test_audio_product"),
                KnowledgeScopeFilter(scope=KnowledgeScope.STORE, scope_key="demo_audio_store"),
            ),
        )
        result = self.registry.execute("search_knowledge", context, {
            "query": "reset instructions",
            "knowledge_type": "USER_GUIDE",
            "topic": "AUDIO",
            "top_k": 3,
        })
        self.assertTrue(result.success)
        evidence = result.data[0]
        self.assertEqual(evidence["evidence_id"], "manual-1:reset")
        self.assertEqual(evidence["retrieval_method"], "HYBRID")
        self.assertEqual(evidence["retrieval_score"], 0.875)
        request = self.retrieval.search.call_args.args[0]
        self.assertEqual(request.query, "reset instructions")
        self.assertEqual(request.knowledge_type, KnowledgeType.USER_GUIDE)
        self.assertEqual(request.topic, "AUDIO")
        self.assertEqual(request.top_k, 3)
        self.assertEqual(
            [(item.scope, item.scope_key) for item in request.scope_filters],
            [
                (KnowledgeScope.PRODUCT, "test_audio_product"),
                (KnowledgeScope.STORE, "demo_audio_store"),
            ],
        )
        properties = self.registry.get("search_knowledge").input_schema["properties"]
        for untrusted_identity in ("scope_filters", "scope_key", "product_key", "store_key", "user_id"):
            self.assertNotIn(untrusted_identity, properties)
        self.orders.get_user_order_item.assert_not_called()
        self.products.get_product.assert_not_called()
        self.after_sales.check_eligibility.assert_not_called()

    def test_search_knowledge_blank_query_or_topic_is_rejected_before_service_call(self):
        for arguments in ({"query": "   "}, {"query": "valid", "topic": "  "}):
            with self.subTest(arguments=arguments):
                result = self.registry.execute("search_knowledge", self.context, arguments)
                self.assertEqual(result.error.code, "TOOL_ARGUMENTS_INVALID")
        self.retrieval.search.assert_not_called()

    def test_search_knowledge_empty_result_is_an_empty_evidence_array(self):
        self.retrieval.search.return_value = SimpleNamespace(results=[])
        result = self.registry.execute("search_knowledge", self.context, {
            "query": "unrelated query", "search_scope": "PLATFORM",
        })
        self.assertTrue(result.success)
        self.assertEqual(result.data, [])

    def test_search_knowledge_rejects_caller_supplied_scope_and_identity(self):
        for field, value in (
            ("scope_filters", []),
            ("scope_key", "forged_product"),
            ("store_key", "forged_store"),
            ("user_id", 999),
            ("conversation_id", 999),
        ):
            with self.subTest(field=field):
                result = self.registry.execute(
                    "search_knowledge", self.context, {"query": "reset", field: value},
                )
                self.assertEqual(result.error.code, "TOOL_ARGUMENTS_INVALID")
        self.retrieval.search.assert_not_called()
