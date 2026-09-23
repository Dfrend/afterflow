from app.core.exceptions import ResourceNotFound
from app.models import Product
from app.repositories.products import ProductRepository


class ProductService:
    """Stable product lookup entry point for APIs and other services."""

    def __init__(self, repository: ProductRepository) -> None:
        self.repository = repository

    def get_product(self, product_id: int) -> Product:
        product = self.repository.get_by_id(product_id)
        if product is None:
            raise ResourceNotFound(
                "商品不存在",
                code="PRODUCT_NOT_FOUND",
                details={"product_id": product_id},
            )
        return product
