"""Opt-in DeepSeek/PostgreSQL warranty confirmation smoke test with cleanup."""

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.db.session import SessionLocal
from app.main import app
from app.models import (AfterSalesCase, ConfirmationRequest, Conversation,
                        HandoffTicket, Message, Order, OrderItem, OrderStatus,
                        Product, User)
from app.scripts.ordinary_after_sales_smoke_test import TracedLLM, TracedRegistry
from app.scripts.seed import PRODUCTS


def counts():
    with SessionLocal() as db:
        return {model.__tablename__: db.scalar(select(func.count()).select_from(model))
                for model in (User, Order, OrderItem, Conversation, Message,
                              ConfirmationRequest, AfterSalesCase, HandoffTicket)}


def main():
    before = counts()
    marker = f"T11 smoke {uuid4().hex}"
    user_id = item_id = conversation_id = None
    result = {}
    try:
        with SessionLocal() as db:
            product = db.scalar(select(Product).where(Product.name == PRODUCTS["earbuds"]["name"]))
            if product is None:
                raise RuntimeError("PostgreSQL Seed earbuds product is missing")
            user = User(name=marker)
            now = datetime.now(timezone.utc)
            order = Order(user=user, status=OrderStatus.DELIVERED,
                          total_amount=Decimal(str(product.price)),
                          paid_at=now - timedelta(days=184),
                          shipped_at=now - timedelta(days=183),
                          delivered_at=now - timedelta(days=180))
            item = OrderItem(order=order, product=product, quantity=1,
                             unit_price=Decimal(str(product.price)))
            db.add_all((user, order, item))
            db.flush()
            user_id, item_id = user.id, item.id
            db.commit()
        headers = {"X-User-Id": str(user_id)}
        llm = TracedLLM()
        TracedRegistry.calls = []
        with TestClient(app) as client, \
             patch("app.api.conversations.DeepSeekLLMClient", return_value=llm), \
             patch("app.api.conversations.ToolRegistry", TracedRegistry):
            created = client.post("/conversations", headers=headers, json={})
            created.raise_for_status()
            conversation_id = created.json()["id"]
            first = client.post(f"/conversations/{conversation_id}/messages",
                                headers=headers,
                                json={"content": "耳机左边没声音，买了半年，可以保修吗？"})
            result["first_http"] = first.status_code
            result["first_confirmation"] = (first.json().get("confirmation") or {}).get("status")
            result["first_answer"] = " ".join(
                message["content"] for message in first.json().get("output_messages", []))
            if first.status_code != 201 or result["first_confirmation"]:
                raise RuntimeError("Initial warranty question did not finish as a read-only answer")
            second = client.post(f"/conversations/{conversation_id}/messages",
                                 headers=headers,
                                 json={"content": "我按排障建议检查后左耳还是没有声音，请正式提交质保服务申请；故障是左耳无声。请生成确认请求。"})
            result["second_http"] = second.status_code
            result["second_answer"] = " ".join(
                message["content"] for message in second.json().get("output_messages", []))
            confirmation = second.json().get("confirmation") if second.status_code == 201 else None
            result["confirmation_before"] = confirmation["status"] if confirmation else None
            with SessionLocal() as db:
                result["cases_before_confirm"] = db.scalar(
                    select(func.count()).select_from(AfterSalesCase)
                    .where(AfterSalesCase.order_item_id == item_id))
                result["tickets_before_confirm"] = db.scalar(
                    select(func.count()).select_from(HandoffTicket)
                    .where(HandoffTicket.conversation_id == conversation_id))
            if confirmation:
                confirmed = client.post(f"/confirmations/{confirmation['id']}/confirm",
                                        headers=headers, json={})
                result["confirm_http"] = confirmed.status_code
                result["confirmation_after"] = confirmed.json().get("confirmation", {}).get("status")
                result["tool_result"] = confirmed.json().get("tool_result")
                result["final_messages"] = confirmed.json().get("output_messages")
            with SessionLocal() as db:
                conversation = db.get(Conversation, conversation_id)
                result["conversation_status"] = conversation.status.value
                result["cases_after_confirm"] = [
                    {"type": case.type.value, "status": case.status.value,
                     "warranty_resolution": case.warranty_resolution.value if case.warranty_resolution else None}
                    for case in db.scalars(select(AfterSalesCase)
                                           .where(AfterSalesCase.order_item_id == item_id))]
                result["tickets_after_confirm"] = [
                    {"status": ticket.status.value, "reason": ticket.reason.value,
                     "related_after_sales_case_id": ticket.related_after_sales_case_id}
                    for ticket in db.scalars(select(HandoffTicket)
                                             .where(HandoffTicket.conversation_id == conversation_id))]
        result["model_tools"] = [call["tool"] for call in llm.calls if call["tool"]]
        result["executed_reads"] = [call["tool"] for call in TracedRegistry.calls]
        result["llm_errors"] = llm.errors
    except Exception as exc:
        result["error"] = type(exc).__name__
    finally:
        if user_id is not None:
            with SessionLocal() as db:
                if conversation_id is not None:
                    db.execute(delete(HandoffTicket)
                               .where(HandoffTicket.conversation_id == conversation_id))
                    db.execute(delete(Message).where(Message.conversation_id == conversation_id))
                    db.execute(delete(ConfirmationRequest)
                               .where(ConfirmationRequest.conversation_id == conversation_id))
                    db.execute(delete(Conversation).where(Conversation.id == conversation_id))
                db.execute(delete(AfterSalesCase).where(AfterSalesCase.user_id == user_id))
                db.execute(delete(OrderItem).where(OrderItem.id == item_id))
                db.execute(delete(Order).where(Order.user_id == user_id))
                db.execute(delete(User).where(User.id == user_id))
                db.commit()
        result["cleanup_verified"] = counts() == before
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
