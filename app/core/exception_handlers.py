from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import (
    AgentInteractionFailed,
    BusinessException,
    BusinessRuleViolation,
    DuplicateRequest,
    PermissionDenied,
    ResourceNotFound,
)
from app.services.knowledge import KnowledgeDocumentLoadError


logger = logging.getLogger(__name__)

BUSINESS_EXCEPTION_STATUS = {
    ResourceNotFound: 404,
    PermissionDenied: 403,
    BusinessRuleViolation: 422,
    DuplicateRequest: 409,
    AgentInteractionFailed: 503,
}


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: Any | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details,
            }
        },
        headers=headers,
    )


async def business_exception_handler(
    request: Request,
    exc: BusinessException,
) -> JSONResponse:
    del request
    status_code = next(
        (
            status
            for exception_type, status in BUSINESS_EXCEPTION_STATUS.items()
            if isinstance(exc, exception_type)
        ),
        500,
    )
    return _error_response(
        status_code=status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )


async def http_exception_handler(
    request: Request,
    exc: StarletteHTTPException,
) -> JSONResponse:
    del request
    detail = exc.detail
    if isinstance(detail, dict):
        code = str(detail.get("code", f"HTTP_{exc.status_code}")).upper()
        message = str(detail.get("message", "HTTP request failed"))
        if "details" in detail:
            details = detail["details"]
        else:
            extras = {
                key: value
                for key, value in detail.items()
                if key not in {"code", "message"}
            }
            details = extras or None
    else:
        code = f"HTTP_{exc.status_code}"
        message = str(detail)
        details = None
    return _error_response(
        status_code=exc.status_code,
        code=code,
        message=message,
        details=details,
        headers=exc.headers,
    )


async def knowledge_load_error_handler(
    request: Request,
    exc: KnowledgeDocumentLoadError,
) -> JSONResponse:
    del request
    logger.error(
        "Knowledge base could not be loaded: %s",
        exc,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return _error_response(
        status_code=500,
        code="KNOWLEDGE_BASE_INVALID",
        message="知识库暂不可用",
    )


async def unhandled_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    del request
    logger.error(
        "Unhandled application error",
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return _error_response(
        status_code=500,
        code="INTERNAL_SERVER_ERROR",
        message="服务器内部错误",
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(BusinessException, business_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(KnowledgeDocumentLoadError, knowledge_load_error_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
