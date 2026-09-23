"""Database repositories."""

from app.repositories.after_sales import AfterSalesRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository

__all__ = ["AfterSalesRepository", "OrderRepository", "ProductRepository"]
