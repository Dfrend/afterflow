from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.repositories.support_agents import SupportAgentRepository
from app.repositories.users import UserRepository
from app.schemas.dev import DevIdentitiesRead
from app.services.dev_identities import DevIdentityService


router = APIRouter(prefix="/dev", tags=["development"])


@router.get("/identities", response_model=DevIdentitiesRead)
def list_dev_identities(db: Annotated[Session, Depends(get_db)]) -> DevIdentitiesRead:
    if get_settings().app_env.casefold() != "development":
        raise HTTPException(
            status_code=404,
            detail={"code": "DEV_IDENTITIES_UNAVAILABLE", "message": "开发身份列表不可用"},
        )
    users, support_agents = DevIdentityService(
        UserRepository(db),
        SupportAgentRepository(db),
    ).list_identities()
    return DevIdentitiesRead.model_validate(
        {"users": users, "support_agents": support_agents}
    )
