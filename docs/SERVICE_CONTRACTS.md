# Service 契约

本文记录其他模块（以及未来 Tool Layer）可复用的当前 Service 能力。Service 返回 ORM 实体或 Pydantic 结果；HTTP API 负责响应 Schema 序列化。Service 不依赖 Agent 或 LLM。

## OrderService

模块：`app.services.orders.OrderService`

- `list_user_orders(user_id) -> list[Order]`：返回该用户订单，Repository 预加载订单项及商品。
- `get_user_order(order_id, user_id) -> Order`：查单后校验所有权，返回含订单项/商品关系的数据。
- 异常：不存在时 `ResourceNotFound(code="ORDER_NOT_FOUND")`；归属其他用户时 `PermissionDenied(code="ORDER_ACCESS_DENIED")`。
- 读取操作，不修改数据。时间事实由实体上的 `created_at`、`paid_at`、`shipped_at`、`delivered_at` 和 `status` 提供。

## ProductService

模块：`app.services.products.ProductService`

- `get_product(product_id) -> Product`：返回完整商品实体，包括 `name`、`brand`、`model`、`category`、`price`、`warranty_months`。
- 不存在时抛 `ResourceNotFound(code="PRODUCT_NOT_FOUND")`；不修改数据。

## AfterSalesService

模块：`app.services.after_sales.AfterSalesService`

- `check_eligibility(user_id, order_item_id, after_sales_type=AfterSalesType.RETURN_REFUND, *, now=None) -> EligibilityResult`：读取订单项、订单、商品及历史售后，返回 `ALLOW` / `DENY` / `MANUAL_REVIEW` 和原因；不接收故障描述，不判断故障责任，不创建或修改记录。`now` 是可选测试时钟入口。
- `create_self_service_case(user_id, request: AfterSalesCaseCreate) -> AfterSalesCase`：仅支持 `REFUND`、`EXCHANGE`、`RETURN_REFUND`；`ALLOW` 和 `MANUAL_REVIEW` 创建 `PENDING`，`DENY` 拒绝。公开 `POST /after-sales` 使用此入口，Schema 也只允许这三类。
- `create_warranty_case(user_id, order_item_id, reason) -> AfterSalesCase`：受控 Service 入口，仅支持创建 `WARRANTY_SERVICE`；只有基础资格 `ALLOW` 才创建 `PENDING` 且 `warranty_resolution=null`。`MANUAL_REVIEW`、`DENY` 不创建。当前无质保 HTTP 创建接口，也没有人工审核或处理方式修改 API。
- `list_user_cases(user_id) -> list[AfterSalesCase]`：只读取该用户的记录，按创建时间倒序，预加载商品信息。
- `get_user_case(case_id, user_id) -> AfterSalesCase`：读取单条并校验归属；不存在为 `ResourceNotFound(code="AFTER_SALES_CASE_NOT_FOUND")`，越权为 `PermissionDenied(code="AFTER_SALES_CASE_ACCESS_DENIED")`。
- `list_open_cases_for_order_item(user_id, order_item_id) -> list[AfterSalesCase]`：校验订单商品存在及归属，只返回 `PENDING`、`PROCESSING`；不存在订单项为 `ResourceNotFound`，越权为 `PermissionDenied`。
- 两种创建共用订单商品行锁、重复校验、部分唯一索引和事务提交。已存在有效售后时 `DuplicateRequest(code="DUPLICATE_AFTER_SALES_CASE")`；其他资格拒绝时 `BusinessRuleViolation(code="AFTER_SALES_NOT_ELIGIBLE")`；商品项/订单缺失时 `ResourceNotFound`；普通售后商品缺失亦为 `ResourceNotFound`，质保商品缺失为资格 `MANUAL_REVIEW` 并拒绝创建；越权为 `PermissionDenied`。

有效/阻止重申状态为 `PENDING`、`PROCESSING`、`COMPLETED`；“进行中列表”仅含前两者。细则见 [BUSINESS_RULES.md](BUSINESS_RULES.md)。

## KnowledgeService

模块：`app.services.knowledge.KnowledgeService`。当前没有名为 `PolicyService` 的实现。

- `get_document(document_id) -> KnowledgeDocument`：按全局唯一 id 返回 metadata、Markdown 正文和相对 `source_path`；不存在时抛 `ResourceNotFound(code="KNOWLEDGE_DOCUMENT_NOT_FOUND")`。
- `list_documents(*, type=None, scope=None, category=None, brand=None, product_id=None) -> list[KnowledgeDocument]`：按给定 metadata 条件组合过滤。
- `get_related_knowledge(*, category=None, brand=None, product_id=None, type=None) -> list[KnowledgeDocument]`：返回所有符合 type 的 GENERAL 文档，加上精确匹配的 CATEGORY、BRAND、PRODUCT 文档，按 scope 优先级及 id 排序。
- 只扫描、校验和读取文件，不修改知识内容，不进行政策判断。文档格式错误抛 `KnowledgeDocumentLoadError`，由应用层返回安全的 500 错误。

## 异常约定

业务异常定义于 `app.core.exceptions`，统一响应：

```json
{"error":{"code":"...","message":"...","details":null}}
```

| 异常 | HTTP | 语义 |
|---|---:|---|
| `ResourceNotFound` | 404 | 业务资源不存在 |
| `PermissionDenied` | 403 | 资源属于其他用户或当前无权访问 |
| `BusinessRuleViolation` | 422 | 请求违反确定性业务规则 |
| `DuplicateRequest` | 409 | 与有效申请冲突/重复 |

HTTP 映射集中在全局异常处理器。FastAPI 请求校验保留框架行为；未知异常记录服务端日志并返回不含 traceback 的 500。`X-User-Id` 当前仅是开发身份机制。
