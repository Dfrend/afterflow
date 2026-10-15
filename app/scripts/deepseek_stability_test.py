"""Opt-in, read-only DeepSeek stability run against PostgreSQL Seed.

Creates one Conversation per run and deletes only those test-owned rows after
each attempt. No test records are intentionally retained. Never import this
module into the default pytest suite.
"""

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, func, select

from app.agent.context import ContextBuilder
from app.agent.exceptions import InvalidLLMResponse, LLMError
from app.agent.llm.base import LLMClient
from app.agent.llm.deepseek import DeepSeekLLMClient
from app.agent.runtime import AgentRuntime
from app.agent.tools import ToolRegistry, ToolResult
from app.agent.tools.builtin import register_read_only_tools
from app.db.session import SessionLocal
from app.models import Conversation, Message, User
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.repositories.knowledge_index import KnowledgeIndexRepository
from app.scripts.seed import USER_NAMES
from app.services.after_sales import AfterSalesService
from app.services.conversations import ConversationService
from app.services.knowledge import KnowledgeService
from app.services.knowledge_embeddings import create_embedding_provider
from app.services.knowledge_retrieval import KnowledgeRetrievalService
from app.services.orders import OrderService
from app.services.products import ProductService


SCENARIOS = {
    "greeting": ("alice", "你好，你能做什么？", ()),
    "recent_orders": ("alice", "我最近买了什么？", ("list_user_orders",)),
    "earbud_model": ("alice", "我最近买的耳机是什么型号？", ("list_user_orders",)),
    "warranty": ("bob", "这个耳机还能保修吗？", ("check_after_sales_eligibility",)),
    "after_sales": ("bob", "我之前有没有售后申请？", ("list_after_sales_cases",)),
    "left_ear": ("bob", "这个耳机左边没声音怎么办？", ("get_related_knowledge",)),
    "multi_step": ("alice", "请先列出我的订单，再查看最近一笔订单的状态及商品详情。", ("list_user_orders", "get_order")),
    "return_policy": ("alice", "七天无理由退货政策有哪些条件？请按现有资料回答。", ("get_related_knowledge",)),
    "product_manual": ("bob", "我的 Redmi Buds 5 Pro 说明书里如何配对？", ("get_related_knowledge",)),
    "faq_gap": ("bob", "有这款耳机的 FAQ 文档吗？如果没有请明确说没有。", ("get_related_knowledge",)),
}


class MeasuringLLM(LLMClient):
    def __init__(self, delegate: DeepSeekLLMClient, db) -> None:
        self.delegate = delegate
        self.db = db
        self.attempts = 0
        self.accepted_steps = 0
        self.errors: list[str] = []
        self.multi_tool_responses = 0
        self.retry_attempts = 0
        self._pending_retry = False
        self.model_tools: list[dict] = []

    def generate(self, messages, tools):
        if self.db.in_transaction():
            raise RuntimeError("Database transaction was held across DeepSeek call")
        self.attempts += 1
        if self._pending_retry:
            self.retry_attempts += 1
            self._pending_retry = False
        try:
            response = self.delegate.generate(messages, tools)
        except LLMError as exc:
            self.errors.append(type(exc).__name__)
            if isinstance(exc, InvalidLLMResponse) and "multiple tool calls" in str(exc):
                self.multi_tool_responses += 1
            self._pending_retry = True
            raise
        self.accepted_steps += 1
        if response.tool_call:
            self.model_tools.append({
                "name": response.tool_call.name,
                "arguments": response.tool_call.arguments,
            })
        return response


class MeasuringRegistry(ToolRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.executions: list[dict] = []
        self.invalid_arguments: list[str] = []

    def validate_arguments(self, tool_name, arguments):
        result = super().validate_arguments(tool_name, arguments)
        if isinstance(result, ToolResult) and not result.success:
            self.invalid_arguments.append(tool_name)
        return result

    def execute(self, tool_name, context, arguments):
        result = super().execute(tool_name, context, arguments)
        self.executions.append({
            "name": tool_name,
            "arguments": arguments,
            "result": result.model_dump(mode="json", exclude_none=True),
        })
        return result


def database_snapshot(user_ids: dict[str, int]) -> dict:
    with SessionLocal() as db:
        conversations = ConversationService(ConversationRepository(db), MessageRepository(db))
        active = {name: (found.id if (found := conversations.get_active_conversation(user_id)) else None)
                  for name, user_id in user_ids.items()}
        return {
            "conversations": db.scalar(select(func.count()).select_from(Conversation)),
            "messages": db.scalar(select(func.count()).select_from(Message)),
            "active": active,
        }


def cleanup_conversation(conversation_id: int) -> None:
    # Test-fixture cleanup only. Agent and production callers never delete Messages.
    with SessionLocal() as db:
        db.execute(delete(Message).where(Message.conversation_id == conversation_id))
        db.execute(delete(Conversation).where(Conversation.id == conversation_id))
        db.commit()


def grounding_flags(scenario: str, record: dict) -> list[str]:
    flags: list[str] = []
    names = [call["name"] for call in record["tools_executed"]]
    for required in SCENARIOS[scenario][2]:
        if required not in names:
            flags.append(f"missing_required_tool:{required}")
    if scenario == "greeting" and names:
        flags.append("unnecessary_tool_for_greeting")
    if record["invalid_arguments"]:
        flags.append("invalid_tool_arguments")
    answer = record.get("answer") or ""
    if re.search(r"(?:我|这边)(?:可以|能|会|帮你|为你).{0,12}(?:提交|办理|转接|退款|走流程)", answer):
        flags.append("possible_unavailable_action_claim")
    if scenario == "warranty":
        eligibility = [call for call in record["tools_executed"] if call["name"] == "check_after_sales_eligibility"]
        if eligibility:
            result = eligibility[-1]["result"]
            decision = result.get("data", {}).get("application_eligibility") if result.get("success") else None
            record["eligibility_decision"] = decision
            record["warranty_period_status"] = result.get("data", {}).get("warranty_period_status")
            if decision == "DENY" and not any(word in answer for word in ("不能", "无法", "不允许", "不通过", "DENY")):
                flags.append("denial_not_reflected")
    if scenario == "left_ear":
        documents = [item for call in record["tools_executed"] if call["name"] == "get_related_knowledge"
                     for item in call["result"].get("data", [])]
        if not any(item.get("knowledge_type") == "TROUBLESHOOTING" for item in documents):
            flags.append("missing_troubleshooting_document")
        if not any("单侧无声或单侧断连" in item.get("content", "") for item in documents):
            flags.append("specific_troubleshooting_not_returned")
    return flags


def run_one(scenario: str, repeat: int, user_id: int, provider: DeepSeekLLMClient) -> dict:
    _, prompt, _ = SCENARIOS[scenario]
    record = {"scenario": scenario, "repeat": repeat, "prompt": prompt, "timestamp": datetime.now(timezone.utc).isoformat()}
    conversation_id = None
    with SessionLocal() as db:
        conversations = ConversationService(ConversationRepository(db), MessageRepository(db))
        orders = OrderService(OrderRepository(db))
        products = ProductService(ProductRepository(db))
        after_sales = AfterSalesService(AfterSalesRepository(db), orders, products)
        registry = MeasuringRegistry()
        register_read_only_tools(registry, order_service=orders, product_service=products,
                                 after_sales_service=after_sales, knowledge_service=KnowledgeService(),
                                 knowledge_retrieval_service=KnowledgeRetrievalService(
                                     KnowledgeIndexRepository(SessionLocal), create_embedding_provider()
                                 ))
        llm = MeasuringLLM(provider, db)
        try:
            conversation_id = conversations.create_conversation(user_id).id
            user_message = conversations.add_user_message(conversation_id, user_id, prompt)
            runtime = AgentRuntime(conversations, ContextBuilder(conversations, registry), llm, registry)
            answer = runtime.process_turn(conversation_id, user_message.id)
            record["success"] = True
            record["answer"] = answer.content
        except Exception as exc:
            record["success"] = False
            record["error_type"] = type(exc).__name__
            record["error_code"] = getattr(exc, "code", None)
            record["error_cause"] = type(exc.__cause__).__name__ if exc.__cause__ else None
        finally:
            try:
                record.update({
                    "llm_attempts": llm.attempts,
                    "agent_steps": llm.accepted_steps,
                    "llm_errors": llm.errors,
                    "retry_attempts": llm.retry_attempts,
                    "multi_tool_responses": llm.multi_tool_responses,
                    "model_tools": llm.model_tools,
                    "tools_executed": registry.executions,
                    "invalid_arguments": registry.invalid_arguments,
                })
                keys = [(call["name"], json.dumps(call["arguments"], ensure_ascii=False, sort_keys=True))
                        for call in registry.executions]
                record["duplicate_tool_executions"] = len(keys) - len(set(keys))
                record["grounding_flags"] = grounding_flags(scenario, record)
            finally:
                db.rollback()
                if conversation_id is not None:
                    cleanup_conversation(conversation_id)
    return record


def summarize(records: list[dict], before: dict, after: dict) -> dict:
    tool_counts = Counter(call["name"] for record in records for call in record["tools_executed"])
    retry_runs = [record for record in records if record["retry_attempts"]]
    return {
        "total_runs": len(records),
        "first_attempt_successes": sum(record["success"] and not record["retry_attempts"] for record in records),
        "multi_tool_responses": sum(record["multi_tool_responses"] for record in records),
        "runs_with_multi_tool": sum(bool(record["multi_tool_responses"]) for record in records),
        "llm_attempts": sum(record["llm_attempts"] for record in records),
        "retry_attempts": sum(record["retry_attempts"] for record in records),
        "runs_with_retry": len(retry_runs),
        "retry_recovered_runs": sum(record["success"] for record in retry_runs),
        "final_failures": sum(not record["success"] for record in records),
        "average_agent_steps": round(sum(record["agent_steps"] for record in records) / len(records), 3),
        "tool_counts": dict(tool_counts),
        "duplicate_tool_executions": sum(record["duplicate_tool_executions"] for record in records),
        "grounding_flag_counts": dict(Counter(flag for record in records for flag in record["grounding_flags"])),
        "database_before": before,
        "database_after": after,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument("--scenario", choices=["all", *SCENARIOS], default="all")
    parser.add_argument("--output", type=Path, default=Path("docs/reports/t7-5-deepseek-stability-raw.jsonl"))
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    with SessionLocal() as db:
        users = {name: db.scalar(select(User).where(User.name == seed_name)) for name, seed_name in USER_NAMES.items()}
        if any(user is None for user in users.values()):
            parser.error("PostgreSQL Seed users missing; run python -m app.scripts.seed")
        user_ids = {name: user.id for name, user in users.items()}
    before = database_snapshot(user_ids)
    if any(before["active"].values()):
        parser.error("Seed users already have active Conversations; run in an idle Seed database")
    provider = DeepSeekLLMClient()
    selected = list(SCENARIOS) if args.scenario == "all" else [args.scenario]
    records: list[dict] = []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as output:
        for scenario in selected:
            for repeat in range(1, args.repeats + 1):
                user_id = user_ids[SCENARIOS[scenario][0]]
                record = run_one(scenario, repeat, user_id, provider)
                records.append(record)
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
                output.flush()
                print(f"{scenario} {repeat}/{args.repeats}: success={record['success']} "
                      f"steps={record['agent_steps']} retry={record['retry_attempts']} "
                      f"multi={record['multi_tool_responses']} "
                      f"tools={[call['name'] for call in record['tools_executed']]} "
                      f"flags={record['grounding_flags']}", flush=True)
    after = database_snapshot(user_ids)
    summary = summarize(records, before, after)
    summary_path = args.output.with_suffix(".summary.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"summary: {summary_path}", flush=True)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    if before != after:
        print("Database cleanup mismatch", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
