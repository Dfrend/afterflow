from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.repositories.products import ProductRepository
from app.schemas.products import ProductRead
from app.services.products import ProductService


router = APIRouter(prefix="/products", tags=["products"])


@router.get("/{product_id}", response_model=ProductRead)
def get_product(
    product_id: int,
    db: Annotated[Session, Depends(get_db)],
) -> ProductRead:
    product = ProductService(ProductRepository(db)).get_product(product_id)
    return ProductRead.model_validate(product)
