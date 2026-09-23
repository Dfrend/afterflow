from sqlalchemy.orm import Session

from app.models import Product


class ProductRepository:
    """Database access for product records."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_id(self, product_id: int) -> Product | None:
        return self.db.get(Product, product_id)
