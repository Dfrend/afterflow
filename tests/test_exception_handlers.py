import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.exception_handlers import register_exception_handlers
from app.core.exceptions import (
    BusinessRuleViolation,
    DuplicateRequest,
    PermissionDenied,
    ResourceNotFound,
)
from app.services.knowledge import KnowledgeDocumentLoadError


class BusinessExceptionHandlerTests(unittest.TestCase):
    def setUp(self) -> None:
        app = FastAPI()
        register_exception_handlers(app)
        self.app = app

        @app.get("/missing")
        def missing_resource():
            raise ResourceNotFound(
                "订单不存在",
                code="ORDER_NOT_FOUND",
                details={"order_id": 10},
            )

        @app.get("/forbidden")
        def forbidden_resource():
            raise PermissionDenied("无权访问该订单", code="ORDER_ACCESS_DENIED")

        @app.get("/ineligible")
        def ineligible_request():
            raise BusinessRuleViolation(
                "订单尚未签收",
                code="AFTER_SALES_NOT_ELIGIBLE",
            )

        @app.get("/duplicate")
        def duplicate_request():
            raise DuplicateRequest(
                "该订单商品已有有效售后申请",
                code="DUPLICATE_AFTER_SALES_CASE",
            )

        @app.get("/ok")
        def successful_request():
            return {"status": "ok"}

        @app.get("/fault")
        def unexpected_failure():
            raise RuntimeError("database exploded")

        @app.get("/knowledge-invalid")
        def invalid_knowledge():
            raise KnowledgeDocumentLoadError("bad front matter at internal/path.md")

        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    def test_business_exception_status_and_response_mapping(self) -> None:
        cases = (
            ("/missing", 404, "ORDER_NOT_FOUND"),
            ("/forbidden", 403, "ORDER_ACCESS_DENIED"),
            ("/ineligible", 422, "AFTER_SALES_NOT_ELIGIBLE"),
            ("/duplicate", 409, "DUPLICATE_AFTER_SALES_CASE"),
        )
        for path, expected_status, expected_code in cases:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, expected_status)
                body = response.json()
                self.assertEqual(set(body), {"error"})
                self.assertEqual(
                    set(body["error"]),
                    {"code", "message", "details"},
                )
                self.assertEqual(body["error"]["code"], expected_code)

    def test_details_are_preserved_and_success_response_is_unchanged(self) -> None:
        error = self.client.get("/missing").json()["error"]
        self.assertEqual(error["details"], {"order_id": 10})

        success = self.client.get("/ok")
        self.assertEqual(success.status_code, 200)
        self.assertEqual(success.json(), {"status": "ok"})

    def test_unexpected_error_is_logged_and_does_not_expose_traceback(self) -> None:
        with self.assertLogs("app.core.exception_handlers", level="ERROR") as logs:
            with TestClient(self.app, raise_server_exceptions=False) as client:
                response = client.get("/fault")

        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            response.json(),
            {
                "error": {
                    "code": "INTERNAL_SERVER_ERROR",
                    "message": "服务器内部错误",
                    "details": None,
                }
            },
        )
        self.assertNotIn("Traceback", response.text)
        self.assertTrue(any("database exploded" in message for message in logs.output))

    def test_invalid_knowledge_base_returns_safe_server_error(self) -> None:
        with self.assertLogs("app.core.exception_handlers", level="ERROR") as logs:
            response = self.client.get("/knowledge-invalid")

        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            response.json(),
            {
                "error": {
                    "code": "KNOWLEDGE_BASE_INVALID",
                    "message": "知识库暂不可用",
                    "details": None,
                }
            },
        )
        self.assertTrue(any("bad front matter" in message for message in logs.output))


if __name__ == "__main__":
    unittest.main()
