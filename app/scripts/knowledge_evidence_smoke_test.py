"""Opt-in DeepSeek smoke for current-turn Knowledge Evidence attribution.

Run explicitly with: python -m app.scripts.knowledge_evidence_smoke_test --scenario all
Requires configured DeepSeek API, PostgreSQL, and a rebuilt Knowledge index.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, select

from app.agent.context import ContextBuilder
from app.agent.llm.deepseek import DeepSeekLLMClient
from app.agent.runtime import AgentRuntime
from app.agent.tools import ToolRegistry, ToolResult
from app.agent.tools.builtin import register_read_only_tools
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models import (
    AgentRun, AgentStep, Conversation, GuardEvent, Message, Order, OrderItem,
    OrderStatus, Product, ProviderAttempt, ToolObservation, User, WarrantyProvider,
)
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.knowledge_index import KnowledgeIndexRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.services.after_sales import AfterSalesService
from app.services.agent_traces import AgentTraceService
from app.services.conversations import ConversationService
from app.services.knowledge import KnowledgeService
from app.services.knowledge_embeddings import create_embedding_provider
from app.services.knowledge_retrieval import KnowledgeRetrievalService
from app.services.orders import OrderService
from app.services.products import ProductService


SEED_PRODUCT_KEY = "seed_wireless_earbuds"
PROMPTS = {
    "scope_pairing": (
        "我的商品编号为 {product_id}，型号是 Redmi Buds 5 Pro。请先用 get_product 核实商品，"
        "再用 search_knowledge 查询说明书如何配对。不要查询其他商品的安装说明。"
    ),
    "knowledge": (
        "My Seed wireless earbuds have no sound in the left ear. Search the troubleshooting "
        "knowledge and tell me the supported steps."
    ),
    "mixed": (
        "My Seed wireless earbuds have no sound in the left ear. Search troubleshooting "
        "knowledge and check whether this delivered order is still under warranty."
    ),
}


class RecordingRegistry(ToolRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []
        self.scope_contexts: list[dict] = []
        self.results: dict[str, list[ToolResult]] = {}

    def execute(self, tool_name, context, arguments):
        self.calls.append(tool_name)
        self.scope_contexts.append({
            "tool": tool_name,
            "scopes": [s.model_dump(mode="json") for s in context.trusted_knowledge_scopes],
        })
        result = super().execute(tool_name, context, arguments)
        self.results.setdefault(tool_name, []).append(result)
        return result


def run_scenario(scenario: str) -> bool:
    marker = f"T47 evidence smoke {uuid.uuid4().hex}"
    user_id: int | None = None
    conversation_id: int | None = None
    trigger_message_id: int | None = None
    try:
        with SessionLocal() as db:
            conversations = ConversationService(
                ConversationRepository(db), MessageRepository(db),
            )
            orders = OrderService(OrderRepository(db))
            products = ProductService(ProductRepository(db))
            after_sales = AfterSalesService(AfterSalesRepository(db), orders, products)
            product = db.scalar(select(Product).where(Product.knowledge_key == SEED_PRODUCT_KEY))
            if product is None:
                raise RuntimeError(f"Seed Product {SEED_PRODUCT_KEY!r} is missing")

            user = User(name=marker)
            db.add(user)
            db.flush()
            user_id = user.id
            if scenario == "mixed":
                delivered_at = datetime.now(timezone.utc) - timedelta(days=30)
                db.add(Order(
                    user_id=user_id,
                    status=OrderStatus.DELIVERED,
                    total_amount=Decimal("79.00"),
                    delivered_at=delivered_at,
                    items=[OrderItem(
                        product_id=product.id,
                        quantity=1,
                        unit_price=Decimal("79.00"),
                        warranty_provider=WarrantyProvider.BRAND,
                        warranty_months=12,
                    )],
                ))
            db.commit()

            conversation = conversations.create_conversation(user_id)
            conversation_id = conversation.id
            user_message = conversations.add_user_message(
                conversation_id, user_id, PROMPTS[scenario].format(product_id=product.id),
            )
            trigger_message_id = user_message.id

            registry = RecordingRegistry()
            register_read_only_tools(
                registry,
                order_service=orders,
                product_service=products,
                after_sales_service=after_sales,
                knowledge_service=KnowledgeService(),
                knowledge_retrieval_service=KnowledgeRetrievalService(
                    KnowledgeIndexRepository(SessionLocal),
                    create_embedding_provider(get_settings()),
                ),
            )
            traces = AgentTraceService(SessionLocal)
            runtime = AgentRuntime(
                conversations,
                ContextBuilder(conversations, registry),
                DeepSeekLLMClient(get_settings()),
                registry,
                trace_service=traces,
            )
            answer = runtime.process_turn(conversation_id, user_message.id)
            run = traces.get_by_trigger_message(user_message.id)
            if run is None or run.status.value != "COMPLETED":
                raise RuntimeError("Agent Trace did not complete successfully")
            final_facts = run.steps[-1].evaluation_facts or {}
            retrieved = final_facts.get("retrieved_evidence_ids", [])
            used = final_facts.get("used_evidence_ids", [])
            knowledge_tool_names = {"get_related_knowledge", "search_knowledge"}.intersection(registry.calls)
            if scenario in {"knowledge", "scope_pairing"} and "search_knowledge" not in knowledge_tool_names:
                raise RuntimeError(f"Expected search_knowledge to be called; calls={registry.calls}")
            if not knowledge_tool_names:
                raise RuntimeError(f"Expected a Knowledge Tool to be called; calls={registry.calls}")
            knowledge_rows = [
                row for tool_name in knowledge_tool_names
                for result in registry.results.get(tool_name, [])
                if result.success and isinstance(result.data, list)
                for row in result.data if isinstance(row, dict)
            ]
            if not any(
                row.get("scope") == "PRODUCT" and row.get("scope_key") == SEED_PRODUCT_KEY
                for row in knowledge_rows
            ):
                raise RuntimeError("Knowledge retrieval did not return Seed Product scoped Evidence")
            if not retrieved or not used or not set(used).issubset(set(retrieved)):
                raise RuntimeError("Final answer did not validly attribute retrieved Knowledge Evidence")

            if scenario == "scope_pairing":
                if "get_product" not in registry.calls:
                    raise RuntimeError("Expected a verified Business product lookup")
                allowed = {("PLATFORM", "afterflow"), ("CATEGORY", "electronics"),
                           ("BRAND", "xiaomi"), ("PRODUCT", SEED_PRODUCT_KEY)}
                if any((row.get("scope"), row.get("scope_key")) not in allowed for row in knowledge_rows):
                    raise RuntimeError("Knowledge scope boundary violation")
                if not any(row.get("document_id") == "seed_wireless_earbuds_manual" for row in knowledge_rows):
                    raise RuntimeError("Expected the earbud pairing manual")
                print(f"  trusted_scope_contexts={registry.scope_contexts}")

            business_status = None
            if scenario == "mixed":
                if "check_after_sales_eligibility" not in registry.calls:
                    raise RuntimeError("Expected the Business eligibility Tool to be called")
                eligibility = next((
                    result.data for result in registry.results.get("check_after_sales_eligibility", [])
                    if result.success and isinstance(result.data, dict)
                ), None)
                if eligibility is None or not eligibility.get("warranty_period_status"):
                    raise RuntimeError("Business warranty period status was not returned")
                business_status = eligibility["warranty_period_status"]

            print(f"PASS scenario={scenario}")
            print(f"  tool_calls={registry.calls}")
            print(f"  retrieved_evidence_ids={retrieved}")
            print(f"  used_evidence_ids={used}")
            print(f"  retrieval_method={final_facts.get('retrieval_method', [])}")
            print(f"  business_warranty_period_status={business_status}")
            print(f"  answer={answer.content}")
            return True
    except Exception as exc:
        print(f"FAIL scenario={scenario}: {type(exc).__name__}: {exc}")
        return False
    finally:
        if user_id is not None:
            cleanup_scenario(user_id, conversation_id, trigger_message_id, marker)


def cleanup_scenario(
    user_id: int, conversation_id: int | None, trigger_message_id: int | None, marker: str,
) -> None:
    """Remove only this script's temporary trace and fixture rows."""
    if trigger_message_id is not None:
        run_ids = select(AgentRun.id).where(AgentRun.trigger_message_id == trigger_message_id)
    elif conversation_id is not None:
        run_ids = select(AgentRun.id).where(AgentRun.conversation_id == conversation_id)
    else:
        run_ids = select(AgentRun.id).where(AgentRun.id == -1)
    try:
        with SessionLocal.begin() as db:
            db.execute(delete(AgentStep).where(AgentStep.run_id.in_(run_ids)))
            db.execute(delete(ToolObservation).where(ToolObservation.run_id.in_(run_ids)))
            db.execute(delete(GuardEvent).where(GuardEvent.run_id.in_(run_ids)))
            db.execute(delete(ProviderAttempt).where(ProviderAttempt.run_id.in_(run_ids)))
            db.execute(delete(AgentRun).where(AgentRun.id.in_(run_ids)))
            if conversation_id is not None:
                db.execute(delete(Message).where(Message.conversation_id == conversation_id))
                db.execute(delete(Conversation).where(Conversation.id == conversation_id))
            order_ids = select(Order.id).where(Order.user_id == user_id)
            db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
            db.execute(delete(Order).where(Order.user_id == user_id))
            db.execute(delete(User).where(User.id == user_id, User.name == marker))
    except Exception as exc:
        print(f"CLEANUP FAILED user_id={user_id}: {type(exc).__name__}: {exc}", file=sys.stderr)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=("all", "knowledge", "mixed", "scope_pairing"), default="all")
    args = parser.parse_args()
    selected = ("knowledge", "mixed") if args.scenario == "all" else (args.scenario,)
    api_key = get_settings().deepseek_api_key
    if api_key is None or not api_key.get_secret_value().strip():
        parser.error("DEEPSEEK_API_KEY is not configured")
    outcomes = [run_scenario(scenario) for scenario in selected]
    return 0 if all(outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
