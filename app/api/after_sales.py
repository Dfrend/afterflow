from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.models import User
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.schemas.after_sales import (
    AfterSalesCaseCreate,
    AfterSalesCaseCreated,
    AfterSalesCaseDetail,
    AfterSalesCaseListItem,
)
from app.services.after_sales import AfterSalesService
from app.services.orders import OrderService
from app.services.products import ProductService


router = APIRouter(prefix="/after-sales", tags=["after-sales"])


def _build_service(db: Session) -> AfterSalesService:
    return AfterSalesService(
        AfterSalesRepository(db),
        OrderService(OrderRepository(db)),
        ProductService(ProductRepository(db)),
    )


@router.get("", response_model=list[AfterSalesCaseListItem])
def list_after_sales_cases(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[AfterSalesCaseListItem]:
    cases = _build_service(db).list_user_cases(current_user.id)
    return [AfterSalesCaseListItem.model_validate(case) for case in cases]


@router.get("/{case_id}", response_model=AfterSalesCaseDetail)
def get_after_sales_case(
    case_id: int,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> AfterSalesCaseDetail:
    case = _build_service(db).get_user_case(case_id, current_user.id)
    return AfterSalesCaseDetail.model_validate(case)


@router.post("", response_model=AfterSalesCaseCreated, status_code=status.HTTP_201_CREATED)
def create_after_sales_case(
    request: AfterSalesCaseCreate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> AfterSalesCaseCreated:
    service = _build_service(db)
    case = service.create_self_service_case(current_user.id, request)
    return AfterSalesCaseCreated.model_validate(case)
