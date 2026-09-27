"""Persistent confirmation safety state for deferred Tool execution."""

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.agent.tools import ToolRegistry, ToolResult, ToolSideEffect
from app.agent.tools.registry import UnknownToolError
from app.core.exceptions import BusinessRuleViolation, DuplicateRequest, PermissionDenied, ResourceNotFound
from app.models import ConfirmationRequest, ConfirmationStatus, ConversationStatus
from app.repositories.confirmations import ConfirmationRepository
from app.repositories.conversations import ConversationRepository


class ConfirmationService:
    def __init__(self, repository: ConfirmationRepository, conversations: ConversationRepository,
                 tools: ToolRegistry | None = None) -> None:
        self.repository = repository
        self.conversations = conversations
        self.tools = tools
        self.db = repository.db

    def create_request(self, conversation_id: int, user_id: int, tool_name: str,
                       arguments: dict[str, Any], summary: str, *,
                       source_agent_run_id: int | None = None,
                       source_agent_step_no: int | None = None) -> ConfirmationRequest:
        """Freeze schema-validated arguments for a registered confirmable Tool."""
        summary = summary.strip()
        if not summary:
            raise BusinessRuleViolation("确认摘要不能为空", code="CONFIRMATION_SUMMARY_EMPTY")
        try:
            conversation = self._lock_conversation(conversation_id, user_id)
            self._require_active(conversation)
            if self.repository.get_pending(conversation_id) is not None:
                raise DuplicateRequest("会话已有待确认请求", code="CONFIRMATION_PENDING_EXISTS")
            if self.tools is None:
                raise BusinessRuleViolation("确认工具尚未配置", code="CONFIRMATION_TOOL_UNAVAILABLE")
            try:
                tool = self.tools.get(tool_name)
            except UnknownToolError as exc:
                raise BusinessRuleViolation("确认工具不存在", code="CONFIRMATION_TOOL_UNAVAILABLE") from exc
            if tool.side_effect == ToolSideEffect.READ_ONLY or not tool.requires_confirmation:
                raise BusinessRuleViolation("该工具不需要确认", code="CONFIRMATION_TOOL_INVALID")
            validated = self.tools.validate_arguments(tool_name, arguments)
            if isinstance(validated, ToolResult):
                raise BusinessRuleViolation("确认参数无效", code="CONFIRMATION_ARGUMENTS_INVALID")
            try:
                frozen_arguments = json.loads(json.dumps(validated.model_dump(mode="json"), allow_nan=False))
            except (TypeError, ValueError) as exc:
                raise BusinessRuleViolation("确认参数无效", code="CONFIRMATION_ARGUMENTS_INVALID") from exc
            request = ConfirmationRequest(
                conversation_id=conversation_id, tool_name=tool_name,
                arguments=frozen_arguments, summary=summary,
                status=ConfirmationStatus.PENDING,
                source_agent_run_id=source_agent_run_id,
                source_agent_step_no=source_agent_step_no if source_agent_run_id is not None else None,
            )
            self.repository.add(request)
            self.db.commit()
            self.db.refresh(request)
            return request
        except IntegrityError as exc:
            self.db.rollback()
            if ("uq_confirmations_conversation_pending" in str(exc.orig)
                    or "confirmation_requests.conversation_id" in str(exc.orig)):
                raise DuplicateRequest("会话已有待确认请求", code="CONFIRMATION_PENDING_EXISTS") from exc
            raise
        except Exception:
            self.db.rollback()
            raise

    def get_request(self, request_id: int, user_id: int) -> ConfirmationRequest:
        request = self._get(request_id)
        self._check_owner(request.conversation_id, user_id)
        return request

    def get_pending(self, conversation_id: int, user_id: int) -> ConfirmationRequest | None:
        self._check_owner(conversation_id, user_id)
        return self.repository.get_pending(conversation_id)

    def cancel(self, request_id: int, user_id: int) -> ConfirmationRequest:
        try:
            request = self._get(request_id)
            self._lock_conversation(request.conversation_id, user_id)
            self.db.refresh(request)
            self._require_pending(request)
            request.status = ConfirmationStatus.CANCELLED
            request.resolved_at = datetime.now(timezone.utc)
            self.db.commit()
            return request
        except Exception:
            self.db.rollback()
            raise

    def confirm(self, request_id: int, user_id: int) -> ConfirmationRequest:
        """Legacy guard; execution must use the controlled execution service."""
        request = self.get_request(request_id, user_id)
        self._require_pending(request)
        conversation = self.conversations.get_fresh(request.conversation_id)
        self._require_active(conversation)
        raise BusinessRuleViolation(
            "确认执行能力尚未接入；未执行任何业务操作",
            code="CONFIRMATION_EXECUTION_UNAVAILABLE",
        )

    def get_for_execution(self, request_id: int, user_id: int) -> ConfirmationRequest:
        """Lock the conversation and reload frozen state within the caller's transaction."""
        request = self._get(request_id)
        conversation = self._lock_conversation(request.conversation_id, user_id)
        self.db.refresh(request)
        self._require_pending(request)
        self._require_active(conversation)
        return request

    def mark_executed(self, request_id: int, *, after_terminal_handoff: bool = False) -> ConfirmationRequest:
        """Trusted execution path calls this only after the frozen action succeeded."""
        return self._resolve(request_id, ConfirmationStatus.EXECUTED,
                             after_terminal_handoff=after_terminal_handoff)

    def mark_failed(self, request_id: int) -> ConfirmationRequest:
        """Trusted execution path calls this after an attempted action failed."""
        return self._resolve(request_id, ConfirmationStatus.FAILED)

    def _resolve(self, request_id: int, status: ConfirmationStatus,
                 *, after_terminal_handoff: bool = False) -> ConfirmationRequest:
        try:
            request = self._get(request_id)
            conversation = self.conversations.lock(request.conversation_id)
            self.db.refresh(request)
            self._require_pending(request)
            if status == ConfirmationStatus.EXECUTED:
                if after_terminal_handoff:
                    if conversation.status != ConversationStatus.HANDOFF_PENDING:
                        raise BusinessRuleViolation("转人工工作流状态无效", code="CONFIRMATION_WORKFLOW_STATE_INVALID")
                else:
                    self._require_active(conversation)
            request.status = status
            request.resolved_at = datetime.now(timezone.utc)
            self.db.commit()
            return request
        except Exception:
            self.db.rollback()
            raise

    def _get(self, request_id: int) -> ConfirmationRequest:
        request = self.repository.get(request_id)
        if request is None:
            raise ResourceNotFound("确认请求不存在", code="CONFIRMATION_NOT_FOUND")
        return request

    def _check_owner(self, conversation_id: int, user_id: int) -> None:
        conversation = self.conversations.get(conversation_id)
        if conversation is None:
            raise ResourceNotFound("会话不存在", code="CONVERSATION_NOT_FOUND")
        if conversation.user_id != user_id:
            raise PermissionDenied("无权访问该确认请求", code="CONFIRMATION_ACCESS_DENIED")

    def _lock_conversation(self, conversation_id: int, user_id: int):
        conversation = self.conversations.lock(conversation_id)
        if conversation is None:
            raise ResourceNotFound("会话不存在", code="CONVERSATION_NOT_FOUND")
        if conversation.user_id != user_id:
            raise PermissionDenied("无权访问该确认请求", code="CONFIRMATION_ACCESS_DENIED")
        return conversation

    @staticmethod
    def _require_active(conversation) -> None:
        if conversation.status != ConversationStatus.AGENT_ACTIVE:
            raise BusinessRuleViolation("当前会话状态不允许确认执行", code="CONFIRMATION_CONVERSATION_INACTIVE")

    @staticmethod
    def _require_pending(request: ConfirmationRequest) -> None:
        if request.status != ConfirmationStatus.PENDING:
            raise BusinessRuleViolation("确认请求已处理", code="CONFIRMATION_STATE_INVALID")
