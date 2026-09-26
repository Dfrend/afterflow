# Service 契约

本文记录其他模块可复用的当前 Service 能力。业务 Service 返回 ORM 实体或 Pydantic 结果；HTTP API 负责响应 Schema 序列化。业务 Service 不依赖 Agent 或 LLM；`ConversationInteractionService` 是单独的应用编排层。

## OrderService

模块：`app.services.orders.OrderService`

- `list_user_orders(user_id) -> list[Order]`：返回该用户订单，Repository 预加载订单项及商品。
- `get_user_order(order_id, user_id) -> Order`：查单后校验所有权，返回含订单项/商品关系的数据。
- `get_user_order_item(order_item_id, user_id) -> OrderItem`：校验所属订单归属后返回订单商品项及商品，用于生成可信确认摘要；订单项不存在时 `ORDER_ITEM_NOT_FOUND`。
- 异常：不存在时 `ResourceNotFound(code="ORDER_NOT_FOUND")`；归属其他用户时 `PermissionDenied(code="ORDER_ACCESS_DENIED")`。
- 读取操作，不修改数据。时间事实由实体上的 `created_at`、`paid_at`、`shipped_at`、`delivered_at` 和 `status` 提供。

## ProductService

模块：`app.services.products.ProductService`

- `get_product(product_id) -> Product`：返回完整商品实体，包括 `name`、`brand`、`model`、`category`、`price`、`warranty_months`。
- 不存在时抛 `ResourceNotFound(code="PRODUCT_NOT_FOUND")`；不修改数据。

## AfterSalesService

模块：`app.services.after_sales.AfterSalesService`

- `check_eligibility(user_id, order_item_id, after_sales_type=AfterSalesType.RETURN_REFUND, *, now=None) -> EligibilityResult`：读取订单项、订单、商品及历史售后，返回申请资格 `decision`（`ALLOW` / `DENY` / `MANUAL_REVIEW`）和 `reason`。质保类型另返回独立的 `warranty_period_status`（`ACTIVE` / `EXPIRED` / `UNKNOWN`）和可确定时的 `warranty_expires_at`；重复申请导致 `DENY` 不会抹去基础质保期状态。不接收故障描述，不判断故障责任，不创建或修改记录。`now` 是可选测试时钟入口。
- `create_self_service_case(user_id, request: AfterSalesCaseCreate) -> AfterSalesCase`：仅支持 `REFUND`、`EXCHANGE`、`RETURN_REFUND`；`ALLOW` 和 `MANUAL_REVIEW` 创建 `PENDING`，`DENY` 拒绝。公开 `POST /after-sales` 使用此入口，Schema 也只允许这三类。
- `create_warranty_case(user_id, order_item_id, reason) -> AfterSalesCase`：受控 Service 入口，仅支持创建 `WARRANTY_SERVICE`；只有基础资格 `ALLOW` 才创建 `PENDING` 且 `warranty_resolution=null`。`MANUAL_REVIEW`、`DENY` 不创建。当前无质保 HTTP 创建接口，也没有人工审核或处理方式修改 API。
- `list_user_cases(user_id) -> list[AfterSalesCase]`：只读取该用户的记录，按创建时间倒序，预加载商品信息。
- `get_user_case(case_id, user_id) -> AfterSalesCase`：读取单条并校验归属；不存在为 `ResourceNotFound(code="AFTER_SALES_CASE_NOT_FOUND")`，越权为 `PermissionDenied(code="AFTER_SALES_CASE_ACCESS_DENIED")`。
- `list_open_cases_for_order_item(user_id, order_item_id) -> list[AfterSalesCase]`：校验订单商品存在及归属，只返回 `PENDING`、`PROCESSING`；不存在订单项为 `ResourceNotFound`，越权为 `PermissionDenied`。
- 两种创建共用订单商品行锁、重复校验、部分唯一索引和事务提交。已存在有效售后时 `DuplicateRequest(code="DUPLICATE_AFTER_SALES_CASE")`；其他资格拒绝时 `BusinessRuleViolation(code="AFTER_SALES_NOT_ELIGIBLE")`；商品项/订单缺失时 `ResourceNotFound`；普通售后商品缺失亦为 `ResourceNotFound`，质保商品缺失为资格 `MANUAL_REVIEW` 并拒绝创建；越权为 `PermissionDenied`。

有效/阻止重申状态为 `PENDING`、`PROCESSING`、`COMPLETED`；“进行中列表”仅含前两者。细则见 [BUSINESS_RULES.md](BUSINESS_RULES.md)。

## ConversationService

模块：`app.services.conversations.ConversationService`。

- `create_conversation(user_id) -> Conversation`：创建默认 `AGENT_ACTIVE`；已有非 CLOSED 会话时 `DuplicateRequest(code="ACTIVE_CONVERSATION_EXISTS")`。
- `get_conversation_for_runtime(conversation_id) -> Conversation`：仅供可信内部 Runtime 使用，重新读取当前状态；不存在时 `CONVERSATION_NOT_FOUND`。公开用户读取仍必须使用带 `user_id` 的 `get_conversation()`。
- `release_runtime_read_transaction() -> None`：专用 Runtime Session 在读取 Context 或只读 Tool 后调用；确认没有待提交写入，再结束读事务，避免外部 LLM 调用期间保持数据库事务。
- `get_conversation(conversation_id, user_id) -> Conversation`、`get_active_conversation(user_id) -> Conversation | None`、`list_user_conversations(user_id) -> list[Conversation]`、`list_messages(conversation_id, user_id) -> list[Message]`：读取并校验所有权；不存在 `CONVERSATION_NOT_FOUND`，越权 `CONVERSATION_ACCESS_DENIED`。
- `add_user_message(conversation_id, user_id, content)`、`add_agent_message(conversation_id, content)`、`add_system_message(conversation_id, content)`、`add_human_message(conversation_id, content) -> Message`：按状态校验 sender，锁定会话后分配从 1 开始的 sequence，提交消息并刷新 `updated_at`。空内容为 `MESSAGE_CONTENT_EMPTY`，CLOSED 为 `CONVERSATION_CLOSED`，其他不允许的 sender 为 `MESSAGE_SENDER_NOT_ALLOWED`。
- `close_conversation(conversation_id, user_id) -> Conversation`：仅用户自己的 `AGENT_ACTIVE` 可直接关闭；转人工中的会话由 HandoffService 关闭。写入 `closed_at` 和 `updated_at`；非法状态为 `CONVERSATION_STATE_INVALID`。

## ConversationInteractionService

模块：`app.services.conversation_interactions.ConversationInteractionService`。

- `post_user_message(conversation_id, user_id, content) -> ConversationInteractionResult`：先通过 `ConversationService.add_user_message()` 完成权限和状态校验并提交 USER 消息，再重新读取 Conversation 状态。
- `AGENT_ACTIVE`：构造 AgentRuntime，调用 `process_turn()`；Agent 回复由 `ConversationService.add_agent_message()` 独立提交。返回 USER 消息、AGENT 输出消息和最新状态。
- `HANDOFF_PENDING`、`HUMAN_ACTIVE`：只返回已保存的 USER 消息、空输出列表和最新状态，不调用 LLM。`CLOSED` 由 ConversationService 拒绝写入。
- Agent 或 Provider 失败时，USER 消息仍保留；抛出 `AgentInteractionFailed(code="AGENT_TURN_FAILED")`，详情包含 `user_message_id`，不暴露底层错误。该异常映射 HTTP 503。
- `POST /conversations/{id}/messages` 使用此入口，响应 `user_message`、`output_messages`、`conversation_status` 和可空 `confirmation`。Agent 提议普通售后或质保 WRITE Tool 时仅创建 `PENDING` ConfirmationRequest 与 AGENT 确认提示，不执行 Tool。
- 当前 Runtime 通过 `LLMClient` 抽象调用 Fake LLM（自动测试）或 DeepSeek Provider。ToolRegistry 向模型提供七个只读 Tool、普通售后与质保两个需确认的 WRITE Tool。独立 CONTROL/Handoff Tool 不属于现有契约。

## WarrantyWorkflowService

模块：`app.services.warranty_workflows.WarrantyWorkflowService`。

- `check_eligibility(user_id, order_item_id) -> EligibilityResult`：复用 AfterSalesService 的质保资格结果，供提议时生成准确确认摘要。
- `submit(user_id, conversation_id, order_item_id, reason, handoff_summary) -> WarrantyWorkflowResult`：仅在 `ConfirmationExecutionService` 提供的外层数据库事务内执行。再次调用 `AfterSalesService.check_eligibility(WARRANTY_SERVICE)`；`DENY` 抛 `AFTER_SALES_NOT_ELIGIBLE`，不写入；`MANUAL_REVIEW` 调用 HandoffService，只创建 `PENDING` Ticket 并转为 `HANDOFF_PENDING`；`ALLOW` 调用 `create_warranty_case()` 后调用 `request_handoff()`，返回质保单与 Ticket。提议阶段若已是 `MANUAL_REVIEW`，确认摘要明确说明只转人工、不建正式申请。
- `ALLOW` 成功结果为 `WARRANTY_SERVICE / PENDING / warranty_resolution=null`、`HandoffTicket / PENDING` 和 `Conversation / HANDOFF_PENDING`。建单后 Handoff 失败时抛非业务工作流异常，强制确认执行的外层事务回滚；不能将其转换为可提交的 ToolResult。

## HandoffService

模块：`app.services.handoffs.HandoffService`。

- `request_handoff(conversation_id, reason, summary, related_order_item_id=None, related_after_sales_case_id=None) -> HandoffTicket`：仅 `AGENT_ACTIVE` 可调用，同一事务创建 `PENDING` Ticket 并转为 `HANDOFF_PENDING`；校验非空摘要和关联资源存在且属于会话用户。重复工单为 `HANDOFF_ALREADY_EXISTS`。
- `accept_handoff(ticket_id) -> HandoffTicket`：`HANDOFF_PENDING/PENDING → HUMAN_ACTIVE/PROCESSING`，记录 `accepted_at`。
- `close_handoff(ticket_id) -> HandoffTicket`：`HUMAN_ACTIVE/PROCESSING → CLOSED/CLOSED`，记录 Ticket 与 Conversation 关闭时间。
- 非法状态为 `HANDOFF_STATE_INVALID`；Ticket 缺失为 `HANDOFF_NOT_FOUND`。每次变更在同一数据库事务提交，失败回滚。

## ConfirmationService

模块：`app.services.confirmations.ConfirmationService`。

- `create_request(conversation_id, user_id, tool_name, arguments, summary) -> ConfirmationRequest`：校验会话归属与 `AGENT_ACTIVE` 状态，只接受已注册且需要确认的非 READ_ONLY Tool；经 Tool Schema 严格校验并规范化参数后持久化为 `PENDING`。同时最多一个待确认请求，由 Service 和部分唯一索引双重约束。
- `get_request(request_id, user_id)`、`get_pending(conversation_id, user_id)`：按会话所有权读取；不存在为 `CONFIRMATION_NOT_FOUND`，越权为 `CONFIRMATION_ACCESS_DENIED`。
- `cancel(request_id, user_id)`：`PENDING → CANCELLED`，写入 `resolved_at`，不调用 Tool；已解决请求为 `CONFIRMATION_STATE_INVALID`。即使会话已切换状态，用户仍可取消遗留请求。
- `get_for_execution(request_id, user_id)`：锁定会话并重新加载请求，校验归属、`PENDING` 与 `AGENT_ACTIVE`；受控执行流程使用此入口。独立的 `confirm()` 旧守卫不执行 Tool。
- `POST /confirmations/{id}/confirm` 由 `ConfirmationExecutionService` 处理，只执行已注册的普通售后或质保 Tool，读取冻结参数，返回确认状态、ToolResult 和确定性最终消息；不接收新的业务参数。未注册 Tool 返回 `CONFIRMATION_EXECUTION_UNAVAILABLE`。`POST /confirmations/{id}/cancel` 同样拒绝业务参数；`GET /confirmations/{id}` 提供读取。
- `mark_executed(request_id, after_terminal_handoff=False)`、`mark_failed(request_id)` 仅供受控执行流程调用；前者通常要求会话仍为 `AGENT_ACTIVE`，质保 terminal Tool 成功时要求已转为 `HANDOFF_PENDING`。两者都要求请求为 `PENDING`，并记录 `resolved_at`。HTTP Controller 不直接调用这些状态方法。

## ConfirmationExecutionService

模块：`app.services.confirmation_executions.ConfirmationExecutionService`。

- `confirm(request_id, user_id) -> ConfirmationExecutionResult`：以外层事务锁定会话与待确认请求，经 ToolRegistry 再校验已冻结参数，执行普通售后 Tool 或 `SubmitWarrantyServiceTool → WarrantyWorkflowService`。普通售后成功时原子提交售后记录、`EXECUTED` 和 AGENT 消息；质保成功时原子提交工作流结果、`EXECUTED` 和 SYSTEM 消息。业务失败不重试，提交 `FAILED` 与安全说明。技术异常回滚写入后另行标记 `FAILED`，不向用户泄漏底层错误。
- PostgreSQL 使用会话行锁；SQLite 先取得写锁。售后 Service 自身的 `commit()` 在执行 Session 中只释放保存点，外层事务仍持锁并决定最终提交。重复确认在状态检查处拒绝；售后 Service 的重复申请约束仍是业务最终防线。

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
| `AgentInteractionFailed` | 503 | 用户消息已保存，但 Agent 回复失败 |

HTTP 映射集中在全局异常处理器。FastAPI 请求校验保留框架行为；未知异常记录服务端日志并返回不含 traceback 的 500。`X-User-Id` 当前仅是开发身份机制。
