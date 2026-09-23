from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import User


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
