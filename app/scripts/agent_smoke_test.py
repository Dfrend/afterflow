"""Explicit PostgreSQL + DeepSeek development smoke test.

Run after ``python -m app.scripts.seed`` with DEEPSEEK_API_KEY configured.
This script is deliberately outside the default pytest suite.
"""

import argparse
import json
import sys

from app.agent.context import ContextBuilder
from app.agent.exceptions import AgentRuntimeError, InvalidLLMResponse, LLMError
from app.agent.llm.base import LLMClient
from app.agent.llm.deepseek import DeepSeekLLMClient
from app.agent.runtime import AgentRuntime
from app.agent.tools import ToolRegistry, ToolResult
from app.agent.tools.builtin import register_read_only_tools
from app.core.exceptions import BusinessException
from app.db.session import SessionLocal
from app.models.enums import ConversationStatus
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.services.after_sales import AfterSalesService
from app.services.conversations import ConversationService
from app.services.knowledge import KnowledgeService
from app.services.orders import OrderService
from app.services.products import ProductService


SCENARIOS = {
    "A": ("alice", "你好，你能做什么？", ()),
    "B": ("alice", "我最近买了什么？", ("list_user_orders",)),
    "C": ("alice", "请先列出我的订单，再查看最近一笔订单的详细状态和商品信息。", ("list_user_orders", "get_order")),
    "D": ("bob", "这个耳机还能保修吗？", ("check_after_sales_eligibility",)),
    "E": ("bob", "这个耳机左边没声音怎么办？", ("get_related_knowledge",)),
}


class LoggingLLM(LLMClient):
    def __init__(self, delegate: DeepSeekLLMClient) -> None:
        self.delegate = delegate
        self.steps = 0
        self.multiple_tool_rejections = 0

    def generate(self, messages, tools):
        self.steps += 1
        print(f"  LLM step {self.steps}: messages={len(messages)}, tools={len(tools)}", flush=True)
        try:
            result = self.delegate.generate(messages, tools)
        except InvalidLLMResponse as exc:
            if "multiple tool calls" in str(exc):
                self.multiple_tool_rejections += 1
                print("  LLM response rejected: multiple Tool Calls", flush=True)
            raise
        if result.tool_call:
            print(f"  Tool call: {result.tool_call.name} {json.dumps(result.tool_call.arguments, ensure_ascii=False, sort_keys=True)}", flush=True)
        return result


class LoggingRegistry(ToolRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []
        self.results: dict[str, list[ToolResult]] = {}
        self.call_details: list[tuple[str, str]] = []
        self.validation_failures: list[str] = []

    def validate_arguments(self, tool_name, arguments):
        validated = super().validate_arguments(tool_name, arguments)
        if isinstance(validated, ToolResult) and not validated.success:
            self.validation_failures.append(tool_name)
            print(f"  Tool arguments rejected: {tool_name}: {validated.error.code}", flush=True)
        return validated

    def execute(self, tool_name, context, arguments):
        result = super().execute(tool_name, context, arguments)
        self.calls.append(tool_name)
        self.call_details.append((tool_name, json.dumps(arguments, ensure_ascii=False, sort_keys=True)))
        self.results.setdefault(tool_name, []).append(result)
        if result.success:
            data = result.data
            summary = f"{len(data)} items" if isinstance(data, list) else (
                f"keys={list(data)}" if isinstance(data, dict) else type(data).__name__
            )
            if tool_name == "check_after_sales_eligibility" and isinstance(data, dict):
                summary += f", decision={data.get('application_eligibility', data.get('decision'))}"
            print(f"  ToolResult: success, {summary}", flush=True)
        else:
            print(f"  ToolResult: error={result.error.code}", flush=True)
        return result


def run_scenario(label: str, user_id: int) -> bool:
    _, prompt, expected = SCENARIOS[label]
    print(f"Scenario {label}: {prompt}", flush=True)
    with SessionLocal() as session:
        conversations = ConversationService(ConversationRepository(session), MessageRepository(session))
        orders = OrderService(OrderRepository(session))
        products = ProductService(ProductRepository(session))
        after_sales = AfterSalesService(AfterSalesRepository(session), orders, products)
        registry = LoggingRegistry()
        register_read_only_tools(registry, order_service=orders, product_service=products,
                                 after_sales_service=after_sales, knowledge_service=KnowledgeService())
        llm = LoggingLLM(DeepSeekLLMClient())
        conversation_id = None
        try:
            # The seed user must have orders; identity comes from this explicit CLI value.
            if not orders.list_user_orders(user_id):
                raise ValueError(f"User {user_id} has no seeded orders")
            session.rollback()
            if conversations.get_active_conversation(user_id) is not None:
                raise ValueError(f"User {user_id} already has an active conversation")
            session.rollback()
            conversation = conversations.create_conversation(user_id)
            conversation_id = conversation.id
            user_message = conversations.add_user_message(conversation_id, user_id, prompt)
            runtime = AgentRuntime(conversations, ContextBuilder(conversations, registry), llm, registry)
            answer = runtime.process_turn(conversation_id, user_message.id)
            print(f"  Final Answer: {answer.content}", flush=True)
            duplicate_calls = len(registry.call_details) - len(set(registry.call_details))
            print(f"  Step count: {llm.steps}; executed tools: {registry.calls}; "
                  f"multiple Tool Call rejections: {llm.multiple_tool_rejections}; "
                  f"duplicate executions: {duplicate_calls}", flush=True)
            missing = [name for name in expected if name not in registry.calls]
            if label == "A" and registry.calls:
                raise ValueError("Expected direct answer without Tool Call")
            if missing:
                raise ValueError(f"Expected tools not called: {missing}")
            if duplicate_calls:
                raise ValueError("Repeated identical Tool execution")
            if registry.validation_failures:
                raise ValueError("Tool arguments did not match Schema")
            if label == "D":
                result = registry.results["check_after_sales_eligibility"][-1]
                if not result.success or result.data.get("application_eligibility") not in ("ALLOW", "DENY", "MANUAL_REVIEW"):
                    raise ValueError("Eligibility Service decision was not returned")
            if label == "E":
                results = registry.results["get_related_knowledge"]
                if not any(result.success and any(item.get("type") == "TROUBLESHOOTING" for item in result.data)
                           for result in results):
                    raise ValueError("Troubleshooting document was not returned")
            print("  PASS", flush=True)
            return True
        except (AgentRuntimeError, LLMError, BusinessException, ValueError) as exc:
            print(f"  FAIL: {type(exc).__name__}: {exc}", flush=True)
            if isinstance(exc.__cause__, LLMError):
                print(f"  LLM cause: {type(exc.__cause__).__name__}: {exc.__cause__}", flush=True)
            print(f"  Step count: {llm.steps}; multiple Tool Call rejections: {llm.multiple_tool_rejections}", flush=True)
            return False
        finally:
            if conversation_id is not None:
                session.rollback()
                conversation = conversations.get_conversation(conversation_id, user_id)
                if conversation.status == ConversationStatus.AGENT_ACTIVE:
                    conversations.close_conversation(conversation_id, user_id)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=["all", *SCENARIOS], default="all")
    parser.add_argument("--alice-user-id", type=int, required=True, help="Seed User Alice's ID")
    parser.add_argument("--bob-user-id", type=int, required=True, help="Seed User Bob's ID")
    args = parser.parse_args()
    selected = list(SCENARIOS) if args.scenario == "all" else [args.scenario]
    try:
        outcomes = [run_scenario(label, args.alice_user_id if SCENARIOS[label][0] == "alice" else args.bob_user_id)
                    for label in selected]
    except (LLMError, BusinessException, ValueError) as exc:
        print(f"Smoke setup failed: {type(exc).__name__}: {exc}", flush=True)
        return 1
    return 0 if all(outcomes) else 1


if __name__ == "__main__":
    sys.exit(main())
