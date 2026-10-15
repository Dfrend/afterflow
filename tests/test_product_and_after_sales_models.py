import unittest
from decimal import Decimal

from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import (
    AfterSalesCase,
    AfterSalesStatus,
    AfterSalesType,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    User,
    WarrantyResolution,
    WarrantyProvider,
)
from app.schemas.after_sales import AfterSalesCaseRead


class ProductAndAfterSalesModelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self) -> None:
        self.engine.dispose()

    def test_product_stable_knowledge_key_persists_and_is_unique(self) -> None:
        with self.session_factory() as db:
            product = Product(
                name="Test headphones", knowledge_key="seed_wireless_earbuds",
                brand="Example Audio", model="EA-100", category="Electronics",
                price=Decimal("49.90"),
            )
            db.add(product)
            db.commit()
            product_id = product.id
            key = product.knowledge_key
            self.assertEqual(db.get(Product, product_id).knowledge_key, key)

            db.add(Product(
                name="Duplicate key", knowledge_key="seed_wireless_earbuds",
                category="Electronics", price=Decimal("1.00"),
            ))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

            db.add(Product(
                name="Blank key", knowledge_key="   ",
                category="Electronics", price=Decimal("1.00"),
            ))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

    def test_order_item_rejects_negative_warranty_and_requires_store_key(self) -> None:
        with self.session_factory() as db:
            user = User(name="Warranty model user")
            product = Product(name="Warranty model product", category="Test", price=Decimal("1.00"))
            order = Order(user=user, status=OrderStatus.DELIVERED, total_amount=Decimal("1.00"))
            db.add_all([user, product, order])
            db.flush()
            db.add(OrderItem(
                order=order, product=product, quantity=1, unit_price=Decimal("1.00"),
                warranty_provider=WarrantyProvider.BRAND, warranty_months=-1,
            ))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

            user = User(name="Store warranty model user")
            product = Product(name="Store warranty model product", category="Test", price=Decimal("1.00"))
            order = Order(user=user, status=OrderStatus.DELIVERED, total_amount=Decimal("1.00"))
            db.add_all([user, product, order])
            db.flush()
            db.add(OrderItem(
                order=order, product=product, quantity=1, unit_price=Decimal("1.00"),
                warranty_provider=WarrantyProvider.STORE, warranty_months=12,
            ))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()

    def test_four_after_sales_types_and_resolutions_persist_and_serialize(self) -> None:
        self.assertEqual([type_.value for type_ in AfterSalesType], ["REFUND", "EXCHANGE", "RETURN_REFUND", "WARRANTY_SERVICE"])
        with self.session_factory() as db:
            user = User(name="Schema Test User")
            product = Product(
                name="Schema Test Product",
                brand="Example",
                model="E-1",
                category="Test",
                price=Decimal("10.00"),
            )
            db.add_all([user, product])
            db.flush()
            order = Order(
                user=user,
                status=OrderStatus.DELIVERED,
                total_amount=Decimal("10.00"),
            )
            db.add(order)
            db.flush()
            items = [
                OrderItem(
                    order=order,
                    product=product,
                    quantity=1,
                    unit_price=Decimal("10.00"),
                    warranty_provider=WarrantyProvider.BRAND,
                    warranty_months=12,
                )
                for _ in AfterSalesType
            ]
            db.add_all(items)
            db.flush()
            cases = [
                AfterSalesCase(
                    user=user,
                    order_item=item,
                    type=case_type,
                    reason="Model coverage test",
                    status=AfterSalesStatus.PENDING,
                )
                for item, case_type in zip(items, AfterSalesType, strict=True)
            ]
            db.add_all(cases)
            db.commit()

            saved_cases = db.scalars(select(AfterSalesCase).order_by(AfterSalesCase.id)).all()
            self.assertEqual([case.type for case in saved_cases], list(AfterSalesType))
            warranty = saved_cases[-1]
            for resolution in (None, WarrantyResolution.REPAIR, WarrantyResolution.REPLACEMENT):
                warranty.warranty_resolution = resolution
                db.commit()
                db.refresh(warranty)
                self.assertEqual(warranty.warranty_resolution, resolution)
                self.assertEqual(AfterSalesCaseRead.model_validate(warranty).warranty_resolution, resolution)
            warranty.warranty_resolution = None
            db.commit()
            self.assertEqual(
                [AfterSalesCaseRead.model_validate(case).type for case in saved_cases],
                list(AfterSalesType),
            )

            duplicate = AfterSalesCase(
                user_id=user.id,
                order_item_id=saved_cases[0].order_item_id,
                type=AfterSalesType.EXCHANGE,
                reason="Concurrent duplicate coverage",
                status=AfterSalesStatus.PROCESSING,
            )
            db.add(duplicate)
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()


if __name__ == "__main__":
    unittest.main()
