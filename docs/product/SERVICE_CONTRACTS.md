# Service 契约

本文记录当前可复用的 Service 能力及 Phase 4 Web 前端实际调用的 HTTP 契约。Phase 1-4 核心能力均已实现；业务 Service 返回实体或应用结果，由 HTTP API 序列化响应。业务 Service 不依赖 Agent 或 LLM；`ConversationInteractionService` 是单独的应用编排层。身份 Header 仍仅用于开发和测试，不是生产认证。

## Web 前端使用的 HTTP API

以下是当前用户端和客服端实际调用的接口索引，不扩展服务端能力。用户业务接口使用 `X-User-Id`；客服接口使用 `X-Support-Agent-Id`；`GET /dev/identities` 不要求身份 Header。

| 操作 | 身份 | 响应 / 语义 |
| --- | --- | --- |
| `GET /dev/identities` | 无 | `DevIdentitiesRead`，包含 `users` 和 `support_agents`，每项只有 `id`、`name`；仅开发环境可用 |
| `GET /orders`、`GET /orders/{order_id}` | User | `OrderRead[]` / `OrderRead`，仅当前用户的订单、订单项和商品 |
| `GET /after-sales`、`GET /after-sales/{case_id}` | User | 售后列表与详情，仅当前用户可见 |
| `POST /after-sales` | User | `AfterSalesCaseCreated`（201）；仅允许 `REFUND`、`EXCHANGE`、`RETURN_REFUND`，不提供普通 HTTP 质保创建 |
| `GET /conversations`、`POST /conversations`、`GET /conversations/{id}` | User | 会话列表、创建结果及有权读取的会话状态 |
| `GET /conversations/{id}/messages`、`POST /conversations/{id}/messages` | User | 持久化 Message 列表；POST 返回 USER 消息、输出消息、会话状态及可空 Confirmation |
| `GET /conversations/{id}/pending-confirmation` | User | `PendingConfirmationRead`；无待确认项时 `confirmation=null` |
| `GET /confirmations/{id}`、`POST /confirmations/{id}/confirm`、`POST /confirmations/{id}/cancel` | User | Confirmation 读取、执行或取消；写请求不能提交新的业务参数，执行结果不带最新 Conversation 状态 |
| `GET /support/handoffs`、`GET /support/handoffs/{ticket_id}` | SupportAgent | 队列返回全部 PENDING 与当前客服自己的 PROCESSING；详情遵守 Ticket assignee 权限 |
| `POST /support/handoffs/{ticket_id}/accept` | SupportAgent | `HandoffDetailRead`；接单由服务端并发控制 |
| `GET /support/handoffs/{ticket_id}/messages`、`POST /support/handoffs/{ticket_id}/messages` | SupportAgent | 当前 assignee 可读消息或发送 HUMAN Message |
| `POST /support/handoffs/{ticket_id}/manual-warranty/approve`、`POST /support/handoffs/{ticket_id}/manual-warranty/reject` | SupportAgent | 人工资格核实通过创建待审质保 Case；拒绝不创建 Case 并终止会话 |
| `POST /support/handoffs/{ticket_id}/warranty/approve`、`POST /support/handoffs/{ticket_id}/warranty/reject` | SupportAgent | 质保批准写入 REPAIR/REPLACEMENT 决定，或拒绝；不执行真实履约 |
| `POST /support/handoffs/{ticket_id}/close` | SupportAgent | `HandoffDetailRead`；结束人工会话，不改变 AfterSalesCase 履约状态 |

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
- `create_warranty_case(user_id, order_item_id, reason) -> AfterSalesCase`：自动资格 Service 入口，仅支持创建 `WARRANTY_SERVICE`；只有基础资格 `ALLOW` 才创建 `PENDING` 且 `warranty_resolution=null`。`MANUAL_REVIEW`、`DENY` 不创建。人工 `MANUAL_REVIEW` 核实通过由独立 `HumanReviewService` 事务处理，不放宽此契约。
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
- 当前 Runtime 通过 `LLMClient` 抽象调用 Fake LLM（自动测试）或 DeepSeek Provider。ToolRegistry 向模型提供七个只读 Tool、普通售后与质保两个需确认的 WRITE Tool，以及唯一允许的 terminal CONTROL Tool `request_handoff`。

## WarrantyWorkflowService

模块：`app.services.warranty_workflows.WarrantyWorkflowService`。

- `check_eligibility(user_id, order_item_id) -> EligibilityResult`：复用 AfterSalesService 的质保资格结果，供提议时生成准确确认摘要。
- `submit(user_id, conversation_id, order_item_id, reason, handoff_summary) -> WarrantyWorkflowResult`：仅在 `ConfirmationExecutionService` 提供的外层数据库事务内执行。再次调用 `AfterSalesService.check_eligibility(WARRANTY_SERVICE)`；`DENY` 抛 `AFTER_SALES_NOT_ELIGIBLE`，不写入；`MANUAL_REVIEW` 通过共享 HandoffWorkflow 只创建 `PENDING` Ticket 并转为 `HANDOFF_PENDING`；`ALLOW` 调用 `create_warranty_case()` 后通过共享 HandoffWorkflow 转人工，返回质保单与 Ticket。当前正在执行的 Confirmation 不会被 Handoff 清理，而由外层流程标记 `EXECUTED`；提议阶段若已是 `MANUAL_REVIEW`，确认摘要明确说明只转人工、不建正式申请。
- `ALLOW` 成功结果为 `WARRANTY_SERVICE / PENDING / warranty_resolution=null`、`HandoffTicket / PENDING` 和 `Conversation / HANDOFF_PENDING`。建单后 Handoff 失败时抛非业务工作流异常，强制确认执行的外层事务回滚；不能将其转换为可提交的 ToolResult。

## HandoffService

模块：`app.services.handoffs.HandoffService`。

- `request_handoff(conversation_id, reason, summary, related_order_item_id=None, related_after_sales_case_id=None, *, commit=True) -> HandoffTicket`：仅 `AGENT_ACTIVE` 可调用；校验非空摘要和关联资源存在且属于会话用户。`commit=False` 供统一 Handoff Workflow 参与外层事务；独立使用时同一事务创建 `PENDING` Ticket 并转为 `HANDOFF_PENDING`。重复工单为 `HANDOFF_ALREADY_EXISTS`。
- `accept_handoff(ticket_id, support_agent_id) -> HandoffTicket`：要求客服 ID 已存在；`HANDOFF_PENDING/PENDING → HUMAN_ACTIVE/PROCESSING`，绑定 assignee 并记录 `accepted_at`。并发接单由锁定 Conversation 后重新检查状态保护。
- `close_handoff(ticket_id, resolution_summary, *, commit=True) -> HandoffTicket`：要求非空处理摘要；`HUMAN_ACTIVE/PROCESSING → CLOSED/CLOSED`，记录 `resolution_summary` 及 Ticket 与 Conversation 关闭时间。HumanReviewService 可用 `commit=False` 将此变更纳入 MANUAL_REVIEW 终止拒绝或受控关闭的外层事务；普通调用默认提交。
- 非法状态为 `HANDOFF_STATE_INVALID`；Ticket 缺失为 `HANDOFF_NOT_FOUND`。每次变更在同一数据库事务提交，失败回滚。


## HandoffWorkflowService

模块：`app.services.handoff_workflows.HandoffWorkflowService`。

- `request_handoff(user_id, conversation_id, reason, summary, *, related_order_item_id=None, related_after_sales_case_id=None, initiating_confirmation_id=None, system_message=None) -> HandoffWorkflowResult`：锁定并验证 Conversation 用户；将旧 `PENDING` Confirmation 改为 `CANCELLED`；经 HandoffService 创建 Ticket；可在同一事务追加 SYSTEM 通知；共同提交或整体回滚。
- `initiating_confirmation_id` 仅供已确认的质保工作流排除当前执行中的 Confirmation，该请求由 `ConfirmationExecutionService` 在同一外层事务标记为 `EXECUTED`。其他旧待确认请求随 Handoff 一起取消。
- Agent 侧 `request_handoff` Tool 只传入有限业务原因和摘要；`user_id`、`conversation_id` 由 ToolContext 注入。当前仅此注册的 terminal CONTROL Tool 可由 AgentRuntime 执行；成功后 Runtime 返回已持久化的 SYSTEM 通知并终止当前 Agent Turn，失败则把失败 ToolResult 交回模型。

## SupportAgentService

模块：`app.services.support_agents.SupportAgentService`。

- `get_support_agent(support_agent_id) -> SupportAgent`：按 ID 解析客服身份；不存在时 `ResourceNotFound(code="SUPPORT_AGENT_NOT_FOUND")`。开发 API 通过 `X-Support-Agent-Id` 解析身份；它与 `X-User-Id` 分离，不是生产认证方案。

## DevIdentityService

模块：`app.services.dev_identities.DevIdentityService`。

- `list_identities() -> (list[User], list[SupportAgent])`：经两个 Repository 按 ID 顺序读取开发身份。HTTP `GET /dev/identities` 只序列化各项 `id`、`name`，响应包含 `users` 和 `support_agents`。
- 路由只在 `APP_ENV=development` 时可用；其他环境返回 `DEV_IDENTITIES_UNAVAILABLE`。该接口无认证功能，不更改 `X-User-Id`、`X-Support-Agent-Id` 解析机制。

## HumanReviewService

模块：`app.services.human_review.HumanReviewService`。

- `list_handoffs(support_agent_id) -> list[HandoffTicket]`：验证客服身份，返回所有 `PENDING` 与该客服自己的 `PROCESSING` Ticket；不返回其他客服的 `PROCESSING` 或 `CLOSED` Ticket。
- `get_handoff(ticket_id, support_agent_id) -> HandoffTicket`、`accept_handoff(ticket_id, support_agent_id) -> HandoffTicket`：详情只允许所有已验证客服读取 PENDING Ticket，PROCESSING/CLOSED 仅当前 assignee 可读取；接单委托 HandoffService 原子执行。
- HTTP `GET /support/handoffs/{ticket_id}` 在权限校验后返回 `HandoffDetailRead`，包括 Conversation 可见消息、`related_order_item`、`related_order` 与售后上下文。`related_order` 只含父 Order 的 `id`、`status`、`created_at`、`paid_at`、`shipped_at`、`delivered_at`；不开放客服通用订单查询。
- `list_conversation_messages(ticket_id, support_agent_id) -> list[Message]`、`add_human_message(ticket_id, support_agent_id, content) -> Message`：仅当前 assignee 且 Ticket 为 `PROCESSING`、Conversation 为 `HUMAN_ACTIVE` 时可用；写入委托 ConversationService。
- `approve_warranty_case(ticket_id, support_agent_id, resolution, review_note)`、`reject_warranty_case(ticket_id, support_agent_id, review_note) -> (AfterSalesCase, Message)`：锁定 Conversation 与 Case；只处理该 Ticket 关联的 `WARRANTY_SERVICE / PENDING / null`。批准设置 `PROCESSING / REPAIR|REPLACEMENT`，拒绝设置 `REJECTED / null`；将 SYSTEM 审核记录、Case 变更放在同一事务。说明不能为空，不执行实际维修或换新，不设置 `COMPLETED`。
- `approve_manual_warranty_eligibility(ticket_id, support_agent_id, reason) -> (AfterSalesCase, Message)`：只允许当前客服处理已接管的 `MANUAL_REVIEW` Ticket；校验其未关联 Case、订单商品存在且属于 Conversation 用户，并锁定订单商品检查有效售后重复。人工通过时在一个事务内创建 `WARRANTY_SERVICE / PENDING / null`、回填 Ticket 关联并追加 SYSTEM 消息；不调用或放宽 `AfterSalesService.create_warranty_case()`。
- `reject_manual_warranty_eligibility(ticket_id, support_agent_id, review_note) -> HandoffTicket`：只允许已接管的 `MANUAL_REVIEW` Ticket；不创建 Case，记录 SYSTEM 消息与 `resolution_summary`，并在同一事务关闭 Ticket 和 Conversation。该终止操作后不能再批准。
- `close_handoff(ticket_id, support_agent_id, resolution_summary) -> HandoffTicket`：仅当前 assignee 可关闭活动 Ticket；拒绝关闭关联 `WARRANTY_SERVICE / PENDING / null` 的 Ticket。允许无 Case 的普通 Ticket，以及已审核为 `PROCESSING / REPAIR`、`PROCESSING / REPLACEMENT` 或 `REJECTED / null` 的质保 Ticket；不修改 AfterSalesCase 状态。
- 开发期人工 API 使用 `X-Support-Agent-Id`：包括查询/接单/消息接口、`POST /support/handoffs/{ticket_id}/warranty/approve`、`POST /support/handoffs/{ticket_id}/warranty/reject`、`POST /support/handoffs/{ticket_id}/manual-warranty/approve`、`POST /support/handoffs/{ticket_id}/manual-warranty/reject` 和 `POST /support/handoffs/{ticket_id}/close`。客服身份不接受 Body 注入。
## ConfirmationService

模块：`app.services.confirmations.ConfirmationService`。

- `create_request(conversation_id, user_id, tool_name, arguments, summary) -> ConfirmationRequest`：校验会话归属与 `AGENT_ACTIVE` 状态，只接受已注册且需要确认的非 READ_ONLY Tool；经 Tool Schema 严格校验并规范化参数后持久化为 `PENDING`。同时最多一个待确认请求，由 Service 和部分唯一索引双重约束。
- `get_request(request_id, user_id)`、`get_pending(conversation_id, user_id)`：按会话所有权读取；请求 ID 不存在为 `CONFIRMATION_NOT_FOUND`，越权为 `CONFIRMATION_ACCESS_DENIED`。Conversation 不存在为 `CONVERSATION_NOT_FOUND`。
- `cancel(request_id, user_id)`：`PENDING → CANCELLED`，写入 `resolved_at`，不调用 Tool；已解决请求为 `CONFIRMATION_STATE_INVALID`。即使会话已切换状态，用户仍可取消遗留请求。
- `get_for_execution(request_id, user_id)`：锁定会话并重新加载请求，校验归属、`PENDING` 与 `AGENT_ACTIVE`；受控执行流程使用此入口。独立的 `confirm()` 旧守卫不执行 Tool。
- `GET /conversations/{conversation_id}/pending-confirmation` 复用 `get_pending(conversation_id, user_id)`，先校验 Conversation 所有权，返回 `PendingConfirmationRead{confirmation: ConfirmationRead | null}`；没有 PENDING 项为 200 + `confirmation=null`，不写状态。EXECUTED/CANCELLED/FAILED 均不返回。
- `POST /confirmations/{id}/confirm` 由 `ConfirmationExecutionService` 处理，只执行已注册的普通售后或质保 Tool，读取冻结参数，返回确认状态、ToolResult 和确定性最终消息；不接收新的业务参数。未注册 Tool 返回 `CONFIRMATION_EXECUTION_UNAVAILABLE`。`POST /confirmations/{id}/cancel` 同样拒绝业务参数；`GET /confirmations/{id}` 提供按 ID 读取。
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


## AgentTraceService

模块：`app.services.agent_traces.AgentTraceService`。

- Runtime 使用独立 Session 最佳努力记录 `AgentRun`、`AgentStep`、`ProviderAttempt`、`ToolObservation` 和 `GuardEvent`。任一 Observation 写入失败只记录应用日志，不改变 Agent / Tool / Provider 结果；Trace 写事务独立于业务 Session。
- `get_run(run_id) -> AgentRun | None`、`get_by_trigger_message(trigger_message_id) -> AgentRun | None`、`list_for_conversation(conversation_id) -> list[AgentRun]`：返回有序 Steps、Provider Attempts、Tool Observations、Guard Events 及 Run 计数；失败 Run 提供 `failure_step_no` 和稳定 `final_error_type`。
- Provider Attempt 按 `step_no + attempt_no` 记录每次真实请求，包括失败重试；Token、request ID、response model 或 finish reason 缺失时为 `null`。
- Tool Observation 分开记录校验与执行；参数校验拒绝不会增加真实 Tool Execution。一次 READ_ONLY Tool dispatch 是一个逻辑 Execution，额外重试单独增加 `tool_retry_count`。
- Guard Event 表示触发事实，Run 的终态表示最终结果，可从同一 Trace 区分中间恢复和最终失败。Trace 不保存 `reasoning_content`、认证信息、Tool 参数或 ToolResult 原文。


## T35 Confirmation / Handoff Correlation

- AgentRuntime 创建需确认的 WRITE Proposal 时，把来源 AgentRun 和 Step 写入 ConfirmationRequest，并把 ConfirmationRequest ID 链接到 AgentStep / ToolObservation。Proposal 后 Run 以 WAITING_CONFIRMATION 结束，ToolExecution 仍为未执行。
- ConfirmationExecutionService 只为真正 dispatch 的 Confirm 调用建立 ConfirmationExecution。它记录 Confirmation ID、来源 Run、Tool、执行时间、状态、error class / error code、最终 Confirmation 状态、输出 Message、AfterSalesCase 与 HandoffTicket ID。ConfirmationRequest 的 EXECUTED / FAILED / CANCELLED 状态是当前权威状态。
- WRITE 业务结果、Confirmation 状态、关键 Message 与 Case / Handoff 在外层事务内共同提交。ConfirmationExecution Trace 在事务提交后独立最佳努力写入：Trace 不会改变业务结果，业务回滚不会显示成功执行；等待用户确认时间不计入 AgentRun latency。
- HandoffWorkflowService 在创建 Ticket 的业务事务中存储来源。Agent request_handoff 标记 AGENT_CONTROL 并链接 Run / Step / SYSTEM Message；确认后的质保工作流标记 CONFIRMATION_WORKFLOW 并链接 Confirmation、原始 AgentRun、Case / SYSTEM Message。后者只属于 Confirmation Workflow，原 AgentRun 保持 WAITING_CONFIRMATION。
- AgentTraceService 的 Run 查询预加载 Proposal、ConfirmationRequest、ConfirmationExecution、HandoffTicket 和关键业务对象 ID；也提供按 Confirmation ID 与 HandoffTicket ID 反向查询来源 AgentRun。
