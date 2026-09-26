from __future__ import annotations

from typing import Any


class BusinessException(Exception):
    """Base class for expected application and domain failures."""

    default_code = "BUSINESS_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: Any | None = None,
    ) -> None:
        self.code = code or self.default_code
        self.message = message
        self.details = details
        super().__init__(message)


class ResourceNotFound(BusinessException):
    default_code = "RESOURCE_NOT_FOUND"


class PermissionDenied(BusinessException):
    default_code = "PERMISSION_DENIED"


class BusinessRuleViolation(BusinessException):
    default_code = "BUSINESS_RULE_VIOLATION"


class DuplicateRequest(BusinessException):
    default_code = "DUPLICATE_REQUEST"


class AgentInteractionFailed(BusinessException):
    default_code = "AGENT_TURN_FAILED"
