from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.exceptions import ResourceNotFound
from app.db.session import get_db
from app.models import SupportAgent, User
from app.repositories.support_agents import SupportAgentRepository
from app.services.support_agents import SupportAgentService


def get_current_user(
    db: Annotated[Session, Depends(get_db)],
    user_id: Annotated[
        int | None,
        Header(alias="X-User-Id", description="Development-only user ID"),
    ] = None,
) -> User:
    """Resolve a development identity until the project has real authentication."""
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "authentication_required", "message": "请提供当前用户身份"},
        )

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_user", "message": "当前用户不存在"},
        )
    return user


def get_current_support_agent(
    db: Annotated[Session, Depends(get_db)],
    support_agent_id: Annotated[
        int | None,
        Header(alias="X-Support-Agent-Id", description="Development-only support agent ID"),
    ] = None,
) -> SupportAgent:
    """Resolve a development support identity, separate from X-User-Id."""
    if support_agent_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "support_agent_authentication_required", "message": "请提供当前客服身份"},
        )
    try:
        return SupportAgentService(SupportAgentRepository(db)).get_support_agent(support_agent_id)
    except ResourceNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_support_agent", "message": "当前客服身份不存在"},
        ) from exc
