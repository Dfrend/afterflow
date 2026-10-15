"""Resolve T36 fixture aliases and prepare isolated, disposable Seed data."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from app.evals.dataset import (
    EvalCase, EvalFixture, FixtureInventory, MissingFixtureResourceError,
    validate_fixture_availability,
)
from app.evals.runner import EvalFixtureFailure
from app.models import Order, OrderItem, Product, User
from app.repositories.after_sales import AfterSalesRepository
from app.repositories.eval_fixtures import EvalFixtureRepository
from app.repositories.orders import OrderRepository
from app.repositories.products import ProductRepository
from app.repositories.support_agents import SupportAgentRepository
from app.repositories.users import UserRepository
from app.services.after_sales import AfterSalesService
from app.services.dev_identities import DevIdentityService
from app.services.knowledge import KnowledgeService
from app.services.orders import OrderService
from app.services.products import ProductService


@dataclass
class SeedCatalog:
    inventory: FixtureInventory
    users: dict[str, User] = field(default_factory=dict)
    products: dict[str, Product] = field(default_factory=dict)
    orders: dict[str, Order] = field(default_factory=dict)
    order_items: dict[str, OrderItem] = field(default_factory=dict)
    after_sales_case_ids: dict[str, list[int]] = field(default_factory=dict)


@dataclass
class PreparedFixture:
    fixture_id: str
    user_id: int
    owns_user: bool
    product_ids: dict[str, int]
    product_knowledge_keys: dict[str, str]
    order_ids: dict[str, int]
    order_item_ids: dict[str, int]
    initial_after_sales_case_ids: list[int] = field(default_factory=list)
    conversation_id: int | None = None


class EvalFixtureService:
    """Service boundary for Eval-only preparation, availability checks and cleanup."""

    def __init__(
        self,
        session_factory: Callable[[], Session] | sessionmaker,
        knowledge: KnowledgeService | None = None,
    ):
        self.session_factory = session_factory
        self.knowledge = knowledge or KnowledgeService()

    def prepare(
        self, fixture: EvalFixture, case: EvalCase, eval_run_id: str, repetition: int
    ) -> PreparedFixture:
        from app.scripts.seed import ORDER_SEEDS, PRODUCTS, USER_NAMES

        with self.session_factory() as db:
            catalog = self._seed_catalog(db, USER_NAMES, PRODUCTS, ORDER_SEEDS)
            try:
                validate_fixture_availability(fixture, catalog.inventory)
            except MissingFixtureResourceError as exc:
                raise EvalFixtureFailure("FIXTURE_RESOURCE_MISSING", str(exc)) from exc

            self._validate_knowledge_product_links(fixture, catalog)
            product_ids = {
                key: catalog.products[key].id
                for key in fixture.required_seed.products
            }
            order_ids = {
                key: catalog.orders[key].id
                for key in fixture.required_seed.orders
            }
            order_item_ids = {
                key: catalog.order_items[key].id
                for key in fixture.required_seed.order_items
            }

            if fixture.provision is not None:
                product = catalog.products[fixture.provision.product]
                repository = EvalFixtureRepository(db)
                try:
                    user, order, items, existing_case_ids = repository.create_disposable_order(
                        user_name=(
                            f"Eval {eval_run_id[:8]} {case.id[:48]} "
                            f"r{repetition} {uuid4().hex[:8]}"
                        ),
                        product=product,
                        delivered_days_ago=fixture.provision.delivered_days_ago,
                        item_count=fixture.provision.order_items,
                        warranty_provider=fixture.provision.warranty_provider,
                        warranty_months=fixture.provision.warranty_months,
                        store_key=fixture.provision.store_key,
                        existing_case=fixture.provision.existing_after_sales_case,
                    )
                    db.commit()
                except Exception as exc:
                    db.rollback()
                    raise EvalFixtureFailure(
                        "FIXTURE_PROVISION_FAILED",
                        f"Could not provision Fixture {fixture.id!r}: {type(exc).__name__}",
                    ) from exc
                return PreparedFixture(
                    fixture_id=fixture.id,
                    user_id=user.id,
                    owns_user=True,
                    product_ids={fixture.provision.product: product.id},
                    product_knowledge_keys={
                        fixture.provision.product: product.knowledge_key
                    },
                    order_ids={"target": order.id},
                    order_item_ids={"target": items[0].id},
                    initial_after_sales_case_ids=existing_case_ids,
                )

            required_user_keys = fixture.required_seed.users
            if not required_user_keys:
                raise EvalFixtureFailure(
                    "FIXTURE_USER_UNSPECIFIED",
                    f"Fixture {fixture.id!r} has neither a Seed user nor a provision recipe.",
                )
            user_key = required_user_keys[0]
            user = catalog.users[user_key]
            return PreparedFixture(
                fixture_id=fixture.id,
                user_id=user.id,
                owns_user=False,
                product_ids=product_ids,
                product_knowledge_keys={
                    key: catalog.products[key].knowledge_key
                    for key in fixture.required_seed.products
                },
                order_ids=order_ids,
                order_item_ids=order_item_ids,
                initial_after_sales_case_ids=[
                    case_id
                    for order_key in order_item_ids
                    for case_id in catalog.after_sales_case_ids.get(order_key, [])
                ],
            )

    def cleanup(self, prepared: PreparedFixture) -> None:
        with self.session_factory() as db:
            try:
                EvalFixtureRepository(db).delete_case_artifacts(
                    conversation_id=prepared.conversation_id,
                    owned_user_id=prepared.user_id if prepared.owns_user else None,
                )
                db.commit()
            except Exception:
                db.rollback()
                raise

    def _seed_catalog(self, db, user_names, product_specs, order_specs) -> SeedCatalog:
        identities = DevIdentityService(
            UserRepository(db), SupportAgentRepository(db)
        ).list_identities()[0]
        users = {
            key: next((user for user in identities if user.name == name), None)
            for key, name in user_names.items()
        }
        users = {key: user for key, user in users.items() if user is not None}

        orders_service = OrderService(OrderRepository(db))
        product_service = ProductService(ProductRepository(db))
        after_sales_service = AfterSalesService(
            AfterSalesRepository(db), orders_service, product_service
        )
        user_orders = {
            key: orders_service.list_user_orders(user.id)
            for key, user in users.items()
        }
        user_cases = {
            key: after_sales_service.list_user_cases(user.id)
            for key, user in users.items()
        }

        order_specs_by_key = {spec.key: spec for spec in order_specs}
        products: dict[str, Product] = {}
        orders: dict[str, Order] = {}
        order_items: dict[str, OrderItem] = {}
        for spec in order_specs:
            user = users.get(spec.user_key)
            if user is None:
                continue
            expected_product_name = product_specs[spec.product_key]["name"]
            match = next(
                (
                    order
                    for order in user_orders[spec.user_key]
                    if order.status == spec.status
                    and any(item.product.name == expected_product_name for item in order.items)
                ),
                None,
            )
            if match is None:
                continue
            item = next(
                item for item in match.items if item.product.name == expected_product_name
            )
            products[spec.product_key] = product_service.get_product(item.product_id)
            orders[spec.key] = match
            order_items[spec.key] = item

        cases_by_order_key = {
            key: [
                case.id
                for case in user_cases.get(order_specs_by_key[key].user_key, [])
                if case.order_item_id == item.id
            ]
            for key, item in order_items.items()
        }
        seeded_cases = {key for key, case_ids in cases_by_order_key.items() if case_ids}
        inventory = FixtureInventory(
            seed={
                "users": frozenset(users),
                "products": frozenset(products),
                "orders": frozenset(orders),
                "order_items": frozenset(order_items),
                "after_sales_cases": frozenset(seeded_cases),
            },
            knowledge_ids=frozenset(
                document.id for document in self.knowledge.list_documents()
            ),
        )
        return SeedCatalog(inventory, users, products, orders, order_items, cases_by_order_key)

    def _validate_knowledge_product_links(
        self, fixture: EvalFixture, catalog: SeedCatalog
    ) -> None:
        for product_key, expected_key in fixture.knowledge.product_scope_keys.items():
            product = catalog.products[product_key]
            if product.knowledge_key != expected_key:
                raise EvalFixtureFailure(
                    "FIXTURE_PRODUCT_KNOWLEDGE_KEY_MISMATCH",
                    f"Seed product {product_key!r} uses knowledge_key "
                    f"{product.knowledge_key!r}; Fixture requires {expected_key!r}.",
                )
        documents = {
            document.id: document
            for document in self.knowledge.list_documents()
            if document.id in fixture.knowledge.required_ids
        }
        required_product_keys = {
            catalog.products[key].knowledge_key
            for key in fixture.required_seed.products
        }
        for document in documents.values():
            if (
                document.scope.value == "PRODUCT"
                and document.scope_key not in required_product_keys
            ):
                raise EvalFixtureFailure(
                    "FIXTURE_KNOWLEDGE_PRODUCT_MISMATCH",
                    f"Knowledge {document.id!r} targets scope_key "
                    f"{document.scope_key!r}, which is not a required Seed product key.",
                )

        required_store_keys = {
            catalog.order_items[key].store_key
            for key in fixture.required_seed.order_items
            if catalog.order_items[key].store_key is not None
        }
        if fixture.provision is not None and fixture.provision.store_key is not None:
            required_store_keys.add(fixture.provision.store_key)
        for document in documents.values():
            if (
                document.scope.value == "STORE"
                and document.scope_key not in required_store_keys
            ):
                raise EvalFixtureFailure(
                    "FIXTURE_KNOWLEDGE_STORE_MISMATCH",
                    f"Knowledge {document.id!r} targets scope_key "
                    f"{document.scope_key!r}, which is not a verified required "
                    "Seed OrderItem store_key.",
                )
