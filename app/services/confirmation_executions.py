"""Execute a frozen confirmed write exactly once within one outer transaction."""

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from typing import Callable

from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker

from app.agent.tools import ToolContext, ToolRegistry, ToolResult, ToolSideEffect
from app.agent.tools.builtin import register_action_tools
from app.agent.tools.registry import UnknownToolError
from app.core.exceptions import BusinessRuleViolation
from app.models import (
    ConfirmationExecutionStatus, ConfirmationRequest, ConfirmationStatus, HandoffTicket,
    Message, ToolErrorClass,
)
from app.repositories.handoffs import HandoffRepository
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.confirmations import ConfirmationRepository
from app.repositories.conversations import ConversationRepository, MessageRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.services.agent_traces import AgentTraceService
from app.services.after_sales import AfterSalesService
from app.services.confirmations import ConfirmationService
from app.services.conversations import ConversationService
from app.services.handoffs import HandoffService
from app.services.handoff_workflows import HandoffWorkflowService
from app.services.orders import OrderService
from app.services.products import ProductService
from app.services.warranty_workflows import WarrantyWorkflowService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConfirmationExecutionResult:
    confirmation: ConfirmationRequest
    output_message: Message
    tool_result: ToolResult


class ConfirmationExecutionService:
    def __init__(
        self, engine: Engine, *, trace_service: AgentTraceService | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.engine = engine
        self.traces = trace_service or AgentTraceService(sessionmaker(
            bind=engine, autoflush=False, expire_on_commit=False,
        ))
        self.clock = clock or (lambda: datetime.now(timezone.utc))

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
        # The business action, Confirmation state and output Message commit together.
        # Trace is written after that transaction closes so a rolled-back action can
        # never be reported as successful. Confirmation wait time is before started_at.
        started_at: datetime | None = None
        result: ConfirmationExecutionResult | None = None
        technical_failure = False
        output_message_id: int | None = None
        case_id: int | None = None
        handoff_id: int | None = None

        with self.engine.connect() as connection:
            outer = self._begin_outer(connection)
            with Session(bind=connection, expire_on_commit=False,
                         join_transaction_mode="create_savepoint") as db:
                repositories = ConversationRepository(db)
                confirmations = ConfirmationService(ConfirmationRepository(db), repositories)
                conversations = ConversationService(repositories, MessageRepository(db))
                try:
                    request = confirmations.get_for_execution(request_id, user_id)
                    tools = self._tools(db, initiating_confirmation_id=request.id)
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
                    started_at = self.clock()
                    try:
                        tool_result = tools.execute(request.tool_name, context, dict(request.arguments))
                    except Exception:
                        outer.rollback()
                        technical_failure = True
                    else:
                        if tool_result.success:
                            resolved = confirmations.mark_executed(
                                request.id, after_terminal_handoff=tool.terminal_on_success,
                            )
                        else:
                            resolved = confirmations.mark_failed(request.id)
                        if tool_result.success and tool.terminal_on_success:
                            message = conversations.add_system_message(
                                request.conversation_id, tool.confirmation_result_message(tool_result),
                            )
                        else:
                            message = conversations.add_agent_message(
                                request.conversation_id, tool.confirmation_result_message(tool_result),
                            )
                        data = tool_result.data if isinstance(tool_result.data, dict) else {}
                        case_value = data.get("case_id", data.get("id"))
                        case_id = case_value if isinstance(case_value, int) else None
                        handoff_value = data.get("handoff_ticket_id")
                        handoff_id = handoff_value if isinstance(handoff_value, int) else None
                        if handoff_id is not None and message.sender_type.value == "SYSTEM":
                            ticket = HandoffRepository(db).get(handoff_id)
                            if ticket is not None:
                                ticket.system_message_id = message.id
                        output_message_id = message.id
                        db.flush()
                        outer.commit()
                        result = ConfirmationExecutionResult(resolved, message, tool_result)
                except Exception:
                    if outer.is_active:
                        outer.rollback()
                    raise

        if technical_failure:
            result = self._record_technical_failure(request_id, user_id)
        if result is None or started_at is None:
            if result is None:
                raise RuntimeError("Confirmation execution ended without a result")
            return result

        self._record_observation(
            result, started_at, self.clock(),
            output_message_id=result.output_message.id if technical_failure else output_message_id,
            after_sales_case_id=None if technical_failure else case_id,
            handoff_ticket_id=None if technical_failure else handoff_id,
            error_class=(
                ToolErrorClass.TOOL_TECHNICAL_ERROR if technical_failure
                else ToolErrorClass.TOOL_BUSINESS_ERROR if result.tool_result.error is not None
                else None
            ),
        )
        return result

    def _record_observation(
        self, result: ConfirmationExecutionResult, started_at: datetime, finished_at: datetime,
        *, output_message_id: int | None, after_sales_case_id: int | None,
        handoff_ticket_id: int | None, error_class: ToolErrorClass | None,
    ) -> None:
        status = (
            ConfirmationExecutionStatus.SUCCEEDED
            if result.confirmation.status == ConfirmationStatus.EXECUTED
            else ConfirmationExecutionStatus.FAILED
        )
        error = result.tool_result.error
        try:
            self.traces.record_confirmation_execution(
                result.confirmation.id, result.confirmation.source_agent_run_id,
                result.confirmation.tool_name, started_at, finished_at, status,
                None if error is None else error.code, result.confirmation.status,
                error_class=error_class, output_message_id=output_message_id,
                after_sales_case_id=after_sales_case_id,
                handoff_ticket_id=handoff_ticket_id,
            )
        except Exception:
            logger.exception("Confirmation execution trace write failed")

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
