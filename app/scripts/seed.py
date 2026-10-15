from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.db.init_db import init_db
from app.db.session import SessionLocal
from app.models import (
    AfterSalesCase,
    AfterSalesStatus,
    AfterSalesType,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    SupportAgent,
    User,
    WarrantyResolution,
    WarrantyProvider,
)


USER_NAMES = {
    "alice": "Seed User Alice",
    "bob": "Seed User Bob",
}

SUPPORT_AGENT_NAMES = {
    "maya": "Seed Support Agent Maya",
    "li": "Seed Support Agent Li",
}

PRODUCTS = {
    "earbuds": {
        "name": "Seed Wireless Earbuds",
        "knowledge_key": "seed_wireless_earbuds",
        "brand": "Xiaomi",
        "model": "Redmi Buds 5 Pro",
        "category": "Electronics",
        "price": Decimal("199.90"),
    },
    "vacuum": {
        "name": "Seed Robot Vacuum",
        "knowledge_key": "seed_robot_vacuum",
        "brand": "Roborock",
        "model": "Q Revo",
        "category": "Home Appliances",
        "price": Decimal("899.00"),
    },
    "stand": {
        "name": "Seed Laptop Stand",
        "knowledge_key": "seed_laptop_stand",
        "brand": "Baseus",
        "model": "BS-09",
        "category": "Office",
        "price": Decimal("129.00"),
    },
    "keyboard": {
        "name": "Seed Mechanical Keyboard",
        "knowledge_key": "seed_mechanical_keyboard",
        "brand": "Keychron",
        "model": "K8 Pro",
        "category": "Electronics",
        "price": Decimal("399.00"),
    },
    "backpack": {
        "name": "Seed Travel Backpack",
        "knowledge_key": "seed_travel_backpack",
        "brand": "The North Face",
        "model": "Borealis",
        "category": "Bags",
        "price": Decimal("259.00"),
    },
}


@dataclass(frozen=True)
class OrderSeed:
    key: str
    user_key: str
    product_key: str
    status: OrderStatus
    created_days_ago: int
    paid_days_ago: int | None
    shipped_days_ago: int | None
    delivered_days_ago: int | None
    quantity: int = 1
    warranty_provider: WarrantyProvider | None = None
    warranty_months: int | None = None
    store_key: str | None = None


ORDER_SEEDS = (
    OrderSeed(
        key="pending_payment",
        user_key="alice",
        product_key="earbuds",
        status=OrderStatus.PENDING_PAYMENT,
        created_days_ago=2,
        paid_days_ago=None,
        shipped_days_ago=None,
        delivered_days_ago=None,
        warranty_provider=WarrantyProvider.BRAND,
        warranty_months=12,
        store_key=None,
    ),
    OrderSeed(
        key="shipped",
        user_key="alice",
        product_key="vacuum",
        status=OrderStatus.SHIPPED,
        created_days_ago=5,
        paid_days_ago=4,
        shipped_days_ago=2,
        delivered_days_ago=None,
        warranty_provider=WarrantyProvider.BRAND,
        warranty_months=24,
        store_key=None,
    ),
    OrderSeed(
        key="delivered_recent",
        user_key="bob",
        product_key="stand",
        status=OrderStatus.DELIVERED,
        created_days_ago=12,
        paid_days_ago=11,
        shipped_days_ago=10,
        delivered_days_ago=3,
        warranty_provider=WarrantyProvider.STORE,
        warranty_months=12,
        store_key='seed_baseus_store',
    ),
    OrderSeed(
        key="delivered_old",
        user_key="bob",
        product_key="keyboard",
        status=OrderStatus.DELIVERED,
        created_days_ago=20,
        paid_days_ago=19,
        shipped_days_ago=18,
        delivered_days_ago=10,
        warranty_provider=WarrantyProvider.BRAND,
        warranty_months=24,
        store_key=None,
    ),
    OrderSeed(
        key="cancelled",
        user_key="alice",
        product_key="backpack",
        status=OrderStatus.CANCELLED,
        created_days_ago=8,
        paid_days_ago=None,
        shipped_days_ago=None,
        delivered_days_ago=None,
        warranty_provider=WarrantyProvider.NONE,
        warranty_months=0,
        store_key=None,
    ),
    OrderSeed(
        key="warranty_processing",
        user_key="bob",
        product_key="earbuds",
        status=OrderStatus.DELIVERED,
        created_days_ago=35,
        paid_days_ago=34,
        shipped_days_ago=32,
        delivered_days_ago=30,
        warranty_provider=WarrantyProvider.BRAND,
        warranty_months=12,
        store_key=None,
    ),
    OrderSeed(
        key="warranty_pending",
        user_key="alice",
        product_key="stand",
        status=OrderStatus.DELIVERED,
        created_days_ago=20,
        paid_days_ago=19,
        shipped_days_ago=18,
        delivered_days_ago=15,
        warranty_provider=WarrantyProvider.BRAND,
        warranty_months=12,
        store_key=None,
    ),
)


def _at_days_ago(now: datetime, days_ago: int | None) -> datetime | None:
    if days_ago is None:
        return None
    return now - timedelta(days=days_ago)


def _get_or_create_user(session, name: str) -> User:
    user = session.scalar(select(User).where(User.name == name))
    if user is None:
        user = User(name=name)
        session.add(user)
        session.flush()
    return user


def _get_or_create_support_agent(session, name: str) -> SupportAgent:
    support_agent = session.scalar(
        select(SupportAgent).where(SupportAgent.name == name)
    )
    if support_agent is None:
        support_agent = SupportAgent(name=name)
        session.add(support_agent)
        session.flush()
    return support_agent


def _get_or_create_product(
    session,
    *,
    name: str,
    brand: str,
    model: str,
    category: str,
    price: Decimal,
    knowledge_key: str,
) -> Product:
    product = session.scalar(select(Product).where(Product.name == name))
    if product is None:
        product = Product(
            name=name,
            brand=brand,
            model=model,
            category=category,
            price=price,
            knowledge_key=knowledge_key,
        )
        session.add(product)
        session.flush()
    else:
        product.brand = brand
        product.model = model
        product.category = category
        product.price = price
        product.knowledge_key = knowledge_key
    return product


def _get_or_create_order(
    session,
    spec: OrderSeed,
    user: User,
    product: Product,
    now: datetime,
) -> tuple[Order, OrderItem]:
    order = session.scalars(
        select(Order)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .where(
            Order.user_id == user.id,
            OrderItem.product_id == product.id,
        )
        .order_by(Order.id)
    ).first()

    if order is None:
        order = Order(user=user, status=spec.status)
        session.add(order)
    else:
        order.user = user
        order.status = spec.status

    order.created_at = _at_days_ago(now, spec.created_days_ago)
    order.paid_at = _at_days_ago(now, spec.paid_days_ago)
    order.shipped_at = _at_days_ago(now, spec.shipped_days_ago)
    order.delivered_at = _at_days_ago(now, spec.delivered_days_ago)

    price = Decimal(str(product.price))
    order.total_amount = price * spec.quantity

    item = next(
        (existing for existing in order.items if existing.product_id == product.id),
        None,
    )
    if item is None:
        item = OrderItem(order=order, product=product)
        session.add(item)
    item.quantity = spec.quantity
    item.unit_price = price
    item.warranty_provider = spec.warranty_provider
    item.warranty_months = spec.warranty_months
    item.store_key = spec.store_key
    session.flush()
    return order, item


def _get_or_create_case(
    session,
    user: User,
    order_item: OrderItem,
    case_type: AfterSalesType,
    status: AfterSalesStatus,
    reason: str,
    refund_amount: Decimal | None,
    warranty_resolution: WarrantyResolution | None = None,
) -> AfterSalesCase:
    case = session.scalar(
        select(AfterSalesCase).where(
            AfterSalesCase.user_id == user.id,
            AfterSalesCase.order_item_id == order_item.id,
            AfterSalesCase.type == case_type,
        )
    )
    if case is None:
        case = AfterSalesCase(
            user=user,
            order_item=order_item,
            type=case_type,
        )
        session.add(case)

    case.status = status
    case.reason = reason
    case.refund_amount = refund_amount
    case.warranty_resolution = warranty_resolution
    session.flush()
    return case


def seed() -> None:
    """Create or update deterministic local development data."""
    init_db()
    now = datetime.now(timezone.utc)

    with SessionLocal() as session:
        users = {
            key: _get_or_create_user(session, name)
            for key, name in USER_NAMES.items()
        }
        support_agents = {
            key: _get_or_create_support_agent(session, name)
            for key, name in SUPPORT_AGENT_NAMES.items()
        }
        products = {
            key: _get_or_create_product(session, **product_data)
            for key, product_data in PRODUCTS.items()
        }

        seeded_orders: dict[str, tuple[Order, OrderItem]] = {}
        for spec in ORDER_SEEDS:
            seeded_orders[spec.key] = _get_or_create_order(
                session,
                spec,
                users[spec.user_key],
                products[spec.product_key],
                now,
            )

        cases = [
            _get_or_create_case(
                session,
                users["bob"],
                seeded_orders["delivered_recent"][1],
                AfterSalesType.REFUND,
                AfterSalesStatus.PENDING,
                "商品使用后发现功能异常，申请退款",
                Decimal("129.00"),
            ),
            _get_or_create_case(
                session,
                users["bob"],
                seeded_orders["delivered_old"][1],
                AfterSalesType.RETURN_REFUND,
                AfterSalesStatus.COMPLETED,
                "商品与描述不符，已完成退货退款",
                Decimal("399.00"),
            ),
            _get_or_create_case(
                session,
                users["bob"],
                seeded_orders["warranty_processing"][1],
                AfterSalesType.WARRANTY_SERVICE,
                AfterSalesStatus.PROCESSING,
                "耳机出现故障，申请质保维修",
                None,
                WarrantyResolution.REPAIR,
            ),
            _get_or_create_case(
                session,
                users["alice"],
                seeded_orders["warranty_pending"][1],
                AfterSalesType.WARRANTY_SERVICE,
                AfterSalesStatus.PENDING,
                "商品在质保期内故障，提交质保服务请求",
                None,
            ),
        ]
        session.commit()

        print("Seed completed.")
        print(f"users: {len(users)}")
        print(f"support_agents: {len(support_agents)}")
        print(f"products: {len(products)}")
        print(f"orders: {len(seeded_orders)}")
        print(f"after_sales_cases: {len(cases)}")
        print(
            "order_items_with_warranty: "
            f"{sum(item.warranty_provider is not None for _, item in seeded_orders.values())}"
        )
        for key, (order, _) in seeded_orders.items():
            delivered = order.delivered_at.isoformat() if order.delivered_at else "none"
            print(
                f"order[{key}]: id={order.id}, "
                f"status={order.status.value}, delivered_at={delivered}"
            )


if __name__ == "__main__":
    seed()
