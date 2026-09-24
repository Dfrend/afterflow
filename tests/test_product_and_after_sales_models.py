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

    def test_product_brand_model_category_and_warranty_persist(self) -> None:
        with self.session_factory() as db:
            product = Product(
                name="Test headphones",
                brand="Example Audio",
                model="EA-100",
                category="Electronics",
                price=Decimal("49.90"),
                warranty_months=24,
            )
            db.add(product)
            db.commit()

            saved = db.scalar(select(Product).where(Product.name == product.name))
            self.assertIsNotNone(saved)
            self.assertEqual(saved.brand, "Example Audio")
            self.assertEqual(saved.model, "EA-100")
            self.assertEqual(saved.category, "Electronics")
            self.assertEqual(saved.warranty_months, 24)

    def test_negative_warranty_period_is_rejected(self) -> None:
        with self.session_factory() as db:
            db.add(
                Product(
                    name="Invalid warranty product",
                    category="Test",
                    price=Decimal("1.00"),
                    warranty_months=-1,
                )
            )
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
                warranty_months=12,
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
