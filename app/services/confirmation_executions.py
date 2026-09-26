"""Execute a frozen confirmed write exactly once within one outer transaction."""

from dataclasses import dataclass

from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.agent.tools import ToolContext, ToolRegistry, ToolResult, ToolSideEffect
from app.agent.tools.builtin import register_action_tools
from app.agent.tools.registry import UnknownToolError
from app.core.exceptions import BusinessRuleViolation
from app.models import ConfirmationRequest, Message
from app.repositories.handoffs import HandoffRepository
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.confirmations import ConfirmationRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.services.after_sales import AfterSalesService
from app.services.confirmations import ConfirmationService
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService
from app.services.handoff_workflows import HandoffWorkflowService
from app.services.orders import OrderService
from app.services.products import ProductService
from app.services.warranty_workflows import WarrantyWorkflowService


@dataclass(frozen=True)
class ConfirmationExecutionResult:
    confirmation: ConfirmationRequest
    output_message: Message
    tool_result: ToolResult


class ConfirmationExecutionService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @staticmethod
    def _begin_outer(connection: Connection):
        if connection.dialect.name == "sqlite":
            # Reserve the writer slot before reading a pending request. This
            # avoids a reader-to-writer deadlock between concurrent confirms.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            return connection.get_transaction()
        return connection.begin()

    @staticmethod
    def _tools(
        db: Session, *, initiating_confirmation_id: int | None = None
    ) -> ToolRegistry:
        orders = OrderService(OrderRepository(db))
        products = ProductService(ProductRepository(db))
        after_sales = AfterSalesService(AfterSalesRepository(db), orders, products)
        conversation_repository = ConversationRepository(db)
        handoffs = HandoffService(
            HandoffRepository(db), conversation_repository
        )
        messages = MessageRepository(db)
        handoff_workflow = HandoffWorkflowService(
            handoffs,
            ConversationService(conversation_repository, messages),
            ConfirmationRepository(db),
        )
        warranty_workflow = WarrantyWorkflowService(
            after_sales,
            handoffs,
            handoff_workflow,
            initiating_confirmation_id=initiating_confirmation_id,
        )
        tools = ToolRegistry()
        register_action_tools(tools, order_service=orders, after_sales_service=after_sales,
                              warranty_workflow=warranty_workflow)
        return tools

    def confirm(self, request_id: int, user_id: int) -> ConfirmationExecutionResult:
        # Service methods may call Session.commit(). On this Session each such
        # commit releases a savepoint; the outer transaction retains the lock
        # and atomically commits the case, confirmation, and Agent message.
        with self.engine.connect() as connection:
            outer = self._begin_outer(connection)
            with Session(bind=connection, expire_on_commit=False,
                         join_transaction_mode="create_savepoint") as db:
                repositories = ConversationRepository(db)
                confirmations = ConfirmationService(ConfirmationRepository(db), repositories)
                conversations = ConversationService(repositories, MessageRepository(db))
                try:
                    request = confirmations.get_for_execution(request_id, user_id)
                    tools = self._tools(
                        db, initiating_confirmation_id=request.id
                    )
                    try:
                        tool = tools.get(request.tool_name)
                    except UnknownToolError as exc:
                        raise BusinessRuleViolation(
                            "确认执行能力尚未接入；未执行任何业务操作",
                            code="CONFIRMATION_EXECUTION_UNAVAILABLE",
                        ) from exc
                    if tool.side_effect != ToolSideEffect.WRITE or not tool.requires_confirmation:
                        raise BusinessRuleViolation(
                            "确认工具不可执行", code="CONFIRMATION_TOOL_INVALID",
                        )
                    context = ToolContext(user_id=user_id, conversation_id=request.conversation_id)
                    try:
                        result = tools.execute(request.tool_name, context, dict(request.arguments))
                    except Exception:
                        outer.rollback()
                        return self._record_technical_failure(request_id, user_id)
                    if result.success:
                        resolved = confirmations.mark_executed(
                            request.id, after_terminal_handoff=tool.terminal_on_success,
                        )
                    else:
                        resolved = confirmations.mark_failed(request.id)
                    if result.success and tool.terminal_on_success:
                        message = conversations.add_system_message(
                            request.conversation_id, tool.confirmation_result_message(result),
                        )
                    else:
                        message = conversations.add_agent_message(
                            request.conversation_id, tool.confirmation_result_message(result),
                        )
                    outer.commit()
                    return ConfirmationExecutionResult(resolved, message, result)
                except Exception:
                    if outer.is_active:
                        outer.rollback()
                    raise

    def _record_technical_failure(self, request_id: int, user_id: int) -> ConfirmationExecutionResult:
        with self.engine.connect() as connection:
            outer = self._begin_outer(connection)
            with Session(bind=connection, expire_on_commit=False,
                         join_transaction_mode="create_savepoint") as db:
                repositories = ConversationRepository(db)
                confirmations = ConfirmationService(ConfirmationRepository(db), repositories)
                conversations = ConversationService(repositories, MessageRepository(db))
                try:
                    request = confirmations.get_for_execution(request_id, user_id)
                    result = ToolResult.failure("ACTION_TOOL_FAILED", "售后申请暂时未能完成")
                    resolved = confirmations.mark_failed(request.id)
                    message = conversations.add_agent_message(
                        request.conversation_id,
                        "售后申请暂时未能完成，未创建新的申请。请稍后通过已有渠道联系人工客服核实。",
                    )
                    outer.commit()
                    return ConfirmationExecutionResult(resolved, message, result)
                except Exception:
                    if outer.is_active:
                        outer.rollback()
                    raise
