"""Opt-in real DeepSeek and PostgreSQL ordinary after-sales HTTP smoke test.

Creates isolated test users, orders, conversations and cases. The finally block
deletes only rows belonging to this invocation. Never run from default pytest.
"""

import json
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.agent.exceptions import InvalidLLMResponse, LLMError
from app.agent.llm.deepseek import DeepSeekLLMClient
from app.agent.tools import ToolRegistry
from app.db.session import SessionLocal
from app.main import app
from app.models import (AfterSalesCase, AfterSalesStatus, AfterSalesType,
                        ConfirmationRequest, Conversation, Message, Order,
                        OrderItem, OrderStatus, Product, User)
from app.scripts.seed import PRODUCTS


class TracedLLM:
    def __init__(self):
        self.delegate = DeepSeekLLMClient()
        self.calls = []
        self.errors = []

    def generate(self, messages, tools):
        try:
            response = self.delegate.generate(messages, tools)
        except LLMError as exc:
            self.errors.append({"type": type(exc).__name__,
                                "multi_tool": isinstance(exc, InvalidLLMResponse)
                                and "multiple tool calls" in str(exc)})
            raise
        self.calls.append({"tool": response.tool_call.name if response.tool_call else None,
                           "arguments": response.tool_call.arguments if response.tool_call else None,
                           "final": response.final_answer})
        return response


class TracedRegistry(ToolRegistry):
    calls = []

    def execute(self, tool_name, context, arguments):
        result = super().execute(tool_name, context, arguments)
        self.calls.append({"tool": tool_name, "arguments": arguments,
                           "result": result.model_dump(mode="json", exclude_none=True)})
        return result


def _counts():
    with SessionLocal() as db:
        return {model.__tablename__: db.scalar(select(func.count()).select_from(model))
                for model in (User, Order, OrderItem, Conversation, Message,
                              ConfirmationRequest, AfterSalesCase)}


def run_scenario(name: str, prompt: str, action: str, *, existing_case=False):
    marker = f"T10 smoke {uuid4().hex}"
    user_id = item_id = conversation_id = None
    record = {"scenario": name, "prompt": prompt, "action": action}
    before = _counts()
    try:
        with SessionLocal() as db:
            product = db.scalar(select(Product).where(Product.name == PRODUCTS["earbuds"]["name"]))
            if product is None:
                raise RuntimeError("PostgreSQL Seed earbuds product is missing")
            user = User(name=marker)
            now = datetime.now(timezone.utc)
            order = Order(user=user, status=OrderStatus.DELIVERED,
                          total_amount=Decimal(str(product.price)),
                          paid_at=now - timedelta(days=3),
                          shipped_at=now - timedelta(days=2),
                          delivered_at=now - timedelta(days=1))
            item = OrderItem(order=order, product=product, quantity=1,
                             unit_price=Decimal(str(product.price)))
            db.add_all((user, order, item))
            db.flush()
            user_id, item_id = user.id, item.id
            if existing_case:
                db.add(AfterSalesCase(user_id=user_id, order_item_id=item_id,
                                      type=AfterSalesType.RETURN_REFUND,
                                      reason="已有退货退款申请", status=AfterSalesStatus.PENDING))
            db.commit()
        headers = {"X-User-Id": str(user_id)}
        llm = TracedLLM()
        TracedRegistry.calls = []
        with TestClient(app) as client, \
             patch("app.api.conversations.DeepSeekLLMClient", return_value=llm), \
             patch("app.api.conversations.ToolRegistry", TracedRegistry):
            created = client.post("/conversations", headers=headers, json={})
            record["create_http"] = created.status_code
            created.raise_for_status()
            conversation_id = created.json()["id"]
            response = client.post(f"/conversations/{conversation_id}/messages",
                                   headers=headers, json={"content": prompt})
            record["message_http"] = response.status_code
            record["message_response"] = response.json()
            record["llm_calls"] = llm.calls
            record["llm_errors"] = llm.errors
            record["tool_calls"] = TracedRegistry.calls
            confirmation = response.json().get("confirmation") if response.status_code == 201 else None
            with SessionLocal() as db:
                record["cases_before_decision"] = db.scalar(
                    select(func.count()).select_from(AfterSalesCase)
                    .where(AfterSalesCase.order_item_id == item_id))
            if confirmation:
                endpoint = "cancel" if action == "cancel" else "confirm"
                decision = client.post(f"/confirmations/{confirmation['id']}/{endpoint}",
                                       headers=headers, json={})
                record["decision_http"] = decision.status_code
                record["decision_response"] = decision.json()
                if endpoint == "confirm":
                    repeated = client.post(f"/confirmations/{confirmation['id']}/confirm",
                                           headers=headers, json={})
                    record["repeat_http"] = repeated.status_code
                    record["repeat_code"] = repeated.json().get("error", {}).get("code")
            with SessionLocal() as db:
                record["cases_after_decision"] = [
                    {"type": case.type.value, "status": case.status.value, "reason": case.reason}
                    for case in db.scalars(select(AfterSalesCase)
                                           .where(AfterSalesCase.order_item_id == item_id))]
    except Exception as exc:
        record["error"] = type(exc).__name__
        record["error_code"] = getattr(exc, "code", None)
    finally:
        if user_id is not None:
            with SessionLocal() as db:
                # Test fixture cleanup only; production Messages are append-only.
                db.execute(delete(AfterSalesCase).where(AfterSalesCase.user_id == user_id))
                if conversation_id is not None:
                    db.execute(delete(Message).where(Message.conversation_id == conversation_id))
                    db.execute(delete(ConfirmationRequest)
                               .where(ConfirmationRequest.conversation_id == conversation_id))
                    db.execute(delete(Conversation).where(Conversation.id == conversation_id))
                db.execute(delete(OrderItem).where(OrderItem.id == item_id))
                db.execute(delete(Order).where(Order.user_id == user_id))
                db.execute(delete(User).where(User.id == user_id))
                db.commit()
        record["cleanup_verified"] = _counts() == before
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=("return_refund", "exchange", "cancel", "duplicate"))
    args = parser.parse_args()
    scenarios = (
        ("return_refund", "帮我把昨天收到的耳机退货退款，原因是不再需要。", "confirm", False),
        ("exchange", "昨天收到的耳机左耳无声，请帮我申请换货，原因是左耳无声。", "confirm", False),
        ("cancel", "请为昨天收到的耳机提交退货退款申请，原因是不再需要。请先生成待确认请求。", "cancel", False),
        ("duplicate", "这个耳机已有退货退款申请，请查一下我还能再申请一次吗？", "none", True),
    )
    for name, prompt, action, existing in scenarios:
        if args.scenario and name != args.scenario:
            continue
        result = run_scenario(name, prompt, action, existing_case=existing)
        confirmation = result.get("message_response", {}).get("confirmation") or {}
        decision = result.get("decision_response", {})
        print(json.dumps({
            "scenario": name,
            "message_http": result.get("message_http"),
            "model_tools": [call["tool"] for call in result.get("llm_calls", []) if call["tool"]],
            "executed_reads": [call["tool"] for call in result.get("tool_calls", [])],
            "llm_errors": result.get("llm_errors"),
            "confirmation_before": confirmation.get("status"),
            "cases_before_decision": result.get("cases_before_decision"),
            "decision_http": result.get("decision_http"),
            "confirmation_after": decision.get("confirmation", decision).get("status"),
            "tool_result": decision.get("tool_result"),
            "cases_after_decision": result.get("cases_after_decision"),
            "repeat_http": result.get("repeat_http"),
            "repeat_code": result.get("repeat_code"),
            "cleanup_verified": result.get("cleanup_verified"),
            "error": result.get("error"),
        }, ensure_ascii=False, default=str), flush=True)


if __name__ == "__main__":
    main()
