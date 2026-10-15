from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.agent.tools.base import Tool, ToolContext, ToolSideEffect
from app.agent.tools.results import ToolResult
from app.schemas.knowledge import KnowledgeScope, KnowledgeType
from app.schemas.knowledge_evidence import KnowledgeEvidence
from app.schemas.knowledge_retrieval import (
    KnowledgeRetrievalRequest,
    KnowledgeScopeFilter,
    RetrievalMethod,
)
from app.services.knowledge import KnowledgeService, stable_scope_key
from app.services.knowledge_retrieval import KnowledgeRetrievalService
from app.services.orders import OrderService
from app.services.products import ProductService


KnowledgeTypeLiteral = Literal[
    "POLICY", "PRODUCT_INFO", "USER_GUIDE", "TROUBLESHOOTING", "SERVICE_INFO", "FAQ"
]


class GetRelatedKnowledgeArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int | None = Field(default=None, gt=0)
    order_item_id: int | None = Field(default=None, gt=0)
    knowledge_type: KnowledgeTypeLiteral | None = None
    topic: str | None = Field(default=None, min_length=1, max_length=100)

    @field_validator("topic")
    @classmethod
    def trim_topic(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("topic must not be blank")
        return value

    @model_validator(mode="after")
    def identify_product_or_order_item(self):
        if self.product_id is not None and self.order_item_id is not None:
            raise ValueError("provide at most one of product_id or order_item_id")
        return self


class SearchKnowledgeArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000)
    search_scope: Literal["CONTEXT", "PLATFORM", "STORE"] = "CONTEXT"
    knowledge_type: KnowledgeTypeLiteral | None = None
    topic: str | None = Field(default=None, min_length=1, max_length=100)
    top_k: int = Field(default=5, ge=1, le=100)

    @field_validator("query")
    @classmethod
    def trim_query(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("query must not be blank")
        return value

    @field_validator("topic")
    @classmethod
    def trim_topic(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("topic must not be blank")
        return value


class GetRelatedKnowledgeTool(Tool):
    name = "get_related_knowledge"
    description = (
        "Get chunk-level Knowledge Evidence by exact metadata. Use a known product_id "
        "or owned order_item_id when available; use owned order_item_id for STORE-scope "
        "warranty guidance so the verified purchase store key is applied. Otherwise use "
        "verified business context. "
        "For warranty eligibility, provider, or period status, use Business Tools; "
        "Knowledge is explanatory text and never overrides Service facts."
    )
    input_model = GetRelatedKnowledgeArguments
    side_effect = ToolSideEffect.READ_ONLY
    requires_confirmation = False
    terminal_on_success = False

    def __init__(
        self,
        products: ProductService,
        orders: OrderService,
        knowledge: KnowledgeService,
    ) -> None:
        self.products = products
        self.orders = orders
        self.knowledge = knowledge

    def execute(self, context: ToolContext, arguments: GetRelatedKnowledgeArguments) -> ToolResult:
        scopes = {
            item.scope: item.scope_key for item in context.trusted_knowledge_scopes
        } or {KnowledgeScope.PLATFORM: "afterflow"}
        if arguments.order_item_id is not None:
            # OrderService verifies ownership and supplies the only trusted STORE key.
            scopes = {KnowledgeScope.PLATFORM: "afterflow"}
            item = self.orders.get_user_order_item(arguments.order_item_id, context.user_id)
            product = item.product
            if product is None:
                raise ValueError("order item product is unavailable")
            if item.store_key:
                scopes[KnowledgeScope.STORE] = item.store_key
        elif arguments.product_id is not None:
            scopes = {KnowledgeScope.PLATFORM: "afterflow"}
            product = self.products.get_product(arguments.product_id)
        else:
            product = None

        if product is not None:
            if product.category:
                scopes[KnowledgeScope.CATEGORY] = stable_scope_key(product.category)
            if product.brand:
                scopes[KnowledgeScope.BRAND] = stable_scope_key(product.brand)
            scopes[KnowledgeScope.PRODUCT] = product.knowledge_key
        documents = self.knowledge.get_related_knowledge(
            scope_keys=scopes,
            knowledge_type=(KnowledgeType(arguments.knowledge_type)
                            if arguments.knowledge_type else None),
            topic=arguments.topic,
        )
        chunks = self.knowledge.build_chunks(documents)
        documents_by_id = {document.document_id: document for document in documents}
        evidence = [
            KnowledgeEvidence(
                evidence_id=chunk.evidence_id,
                document_id=chunk.document_id,
                chunk_id=chunk.chunk_id,
                title=documents_by_id[chunk.document_id].title,
                heading=chunk.heading,
                content=chunk.content,
                knowledge_type=chunk.knowledge_type,
                topic=chunk.topic,
                scope=chunk.scope,
                scope_key=chunk.scope_key,
                retrieval_method=RetrievalMethod.METADATA,
            ).model_dump(mode="json")
            for chunk in chunks
        ]
        return ToolResult.ok(evidence)


class SearchKnowledgeTool(Tool):
    name = "search_knowledge"
    description = (
        "Search Knowledge chunks. search_scope=CONTEXT (default) requires a single "
        "verified product from get_product or an unambiguous owned order result. "
        "Use PLATFORM explicitly for general platform questions; it searches only "
        "the fixed platform scope. STORE requires a verified purchase store from an "
        "owned order result. If KNOWLEDGE_SCOPE_REQUIRED, obtain business context or "
        "ask the user to identify the product/order. Never supply Product/Store keys. "
        "Knowledge cannot decide "
        "warranty eligibility, provider, or warranty period status."
    )
    input_model = SearchKnowledgeArguments
    side_effect = ToolSideEffect.READ_ONLY
    requires_confirmation = False
    terminal_on_success = False

    def __init__(self, retrieval: KnowledgeRetrievalService) -> None:
        self.retrieval = retrieval

    def execute(self, context: ToolContext, arguments: SearchKnowledgeArguments) -> ToolResult:
        if arguments.search_scope == "PLATFORM":
            # An explicit intent selector grants only this fixed scope, not keys.
            scopes = [KnowledgeScopeFilter(scope=KnowledgeScope.PLATFORM, scope_key="afterflow")]
        else:
            scopes = list(context.trusted_knowledge_scopes)
            required_scope = (KnowledgeScope.STORE if arguments.search_scope == "STORE"
                              else KnowledgeScope.PRODUCT)
            if not any(item.scope == required_scope for item in scopes):
                return ToolResult.failure(
                    "KNOWLEDGE_SCOPE_REQUIRED",
                    "缺少已验证的商品或购买店铺 Scope。请先查询商品或本人订单；"
                    "对象不明确时向用户澄清。平台通用问题请明确选择 search_scope=PLATFORM。",
                )
            if arguments.search_scope == "STORE":
                scopes = [item for item in scopes if item.scope == KnowledgeScope.STORE]
        response = self.retrieval.search(KnowledgeRetrievalRequest(
            query=arguments.query,
            scope_filters=scopes,
            knowledge_type=(KnowledgeType(arguments.knowledge_type)
                            if arguments.knowledge_type else None),
            topic=arguments.topic,
            top_k=arguments.top_k,
        ))
        evidence = [
            KnowledgeEvidence(
                evidence_id=result.evidence_id,
                document_id=result.document_id,
                chunk_id=result.chunk_id,
                title=result.title,
                heading=result.heading,
                content=result.content,
                knowledge_type=result.knowledge_type,
                topic=result.topic,
                scope=result.scope,
                scope_key=result.scope_key,
                retrieval_method=result.retrieval_method,
                retrieval_score=result.final_score,
            ).model_dump(mode="json")
            for result in response.results
        ]
        return ToolResult.ok(evidence)
