from app.core.exceptions import PermissionDenied, ResourceNotFound
from app.models import Order, OrderItem
from app.repositories.orders import OrderRepository


class OrderService:
    """Order query rules, including ownership enforcement."""

    def __init__(self, repository: OrderRepository) -> None:
        self.repository = repository

    def list_user_orders(self, user_id: int) -> list[Order]:
        return self.repository.list_for_user(user_id)

    def get_user_order(self, order_id: int, user_id: int) -> Order:
        order = self.repository.get_by_id(order_id)
        if order is None:
            raise ResourceNotFound(
                "订单不存在",
                code="ORDER_NOT_FOUND",
                details={"order_id": order_id},
            )
        if order.user_id != user_id:
            raise PermissionDenied(
                "无权访问该订单",
                code="ORDER_ACCESS_DENIED",
                details={"order_id": order_id},
            )
        return order

    def get_user_order_item(self, order_item_id: int, user_id: int) -> OrderItem:
        """Return an order item only after the owning order is checked."""
        item = self.repository.get_item_by_id(order_item_id)
        if item is None:
            raise ResourceNotFound("订单商品项不存在", code="ORDER_ITEM_NOT_FOUND")
        self.get_user_order(item.order_id, user_id)
        return item
