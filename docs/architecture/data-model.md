# 核心业务数据模型

本文以 `app/models/` 当前 SQLAlchemy 2.x 定义为准。`KnowledgeChunkIndex` 是 Knowledge Markdown 的可重建检索索引，不改变 Markdown Source of Truth。

T13–T20 已按当前模型和 PostgreSQL 16 专项验收同步；Handoff 与售后实体生命周期独立，审核结论不表示实际履约。当前实现售后业务实体、SupportAgent、Conversation、Message、HandoffTicket、ConfirmationRequest，以及 AgentRun / AgentStep、ProviderAttempt、ToolObservation、GuardEvent Trace；知识文档存于 Markdown 文件。

## 实体与字段

### User (`users`)

| 字段 | 类型 | 约束 |
|---|---|---|
| `id` | Integer | 主键 |
| `name` | String(255) | 非空 |

用户关联多个订单、售后记录和 Conversation。

### Product (`products`)

| 字段 | 类型 | 约束 |
|---|---|---|
| `id` | Integer | 主键 |
| `knowledge_key` | String(128) | 非空、非空白且唯一；不依赖数据库主键 |
| `name` | String(255) | 非空 |
| `brand` | String(100) | 可空 |
| `model` | String(100) | 可空 |
| `category` | String(100) | 非空 |
| `price` | Numeric(12, 2) | 非空，`>= 0` |

商品关联多个订单项。`knowledge_key` 是 Knowledge、Seed、Fixture 和 Eval 使用的稳定商品身份。Product 保存商品自身信息；购买时的质保事实属于 OrderItem。

### KnowledgeChunkIndex (`knowledge_chunk_indexes`)

| 字段 | 类型 | 约束 |
|---|---|---|
| `document_id` | String(255) | 复合主键的一部分，来自 Markdown KnowledgeDocument |
| `chunk_id` | String(255) | 复合主键的一部分，来自 T43 KnowledgeChunk |
| `title` | Text | 非空，来自 KnowledgeDocument；旧索引升级后需重建以填充 |
| `heading` / `content` | Text | 非空，保存派生 Chunk 正文 |
| `knowledge_type` | KnowledgeType | 非空，数据库 CHECK 约束枚举值 |
| `topic` | String(100) | 可空 |
| `scope` | KnowledgeScope | 非空，数据库 CHECK 约束枚举值 |
| `scope_key` | String(128) | 非空 |
| `source_path` | Text | 非空，指向 Markdown Source |
| `lexical_text` | Text | 非空，供 PostgreSQL FTS 表达式索引使用 |
| `embedding` | `VECTOR(AFTERFLOW_EMBEDDING_DIMENSION)` | 非空；由运行配置确定，默认 1536，Qwen3 本地配置为 1024 |

唯一 Chunk 身份仍为 `(document_id, chunk_id)`，展示/后续证据键为 `document_id:chunk_id`。PostgreSQL 为 `to_tsvector('simple', lexical_text)` 建立 GIN 索引，为 Embedding 建立 HNSW cosine 索引（SQLAlchemy 类型提供 `<=>` cosine distance），并为 `knowledge_type, scope, scope_key` 建立 B-tree 索引。该表只保存由 Markdown 重建的派生数据，不是 Knowledge Source of Truth；当前无外键到业务表。

### Order (`orders`)

| 字段 | 类型 | 约束 |
|---|---|---|
| `id` | Integer | 主键 |
| `user_id` | Integer | 非空，外键 `users.id`，删除用户时 `RESTRICT`，有索引 |
| `status` | `OrderStatus` | 非空，数据库 CHECK 约束枚举值 |
| `total_amount` | Numeric(12, 2) | 非空，`>= 0` |
| `created_at` | timezone-aware DateTime | 非空，数据库生成默认值 |
| `paid_at` | timezone-aware DateTime | 可空 |
| `shipped_at` | timezone-aware DateTime | 可空 |
| `delivered_at` | timezone-aware DateTime | 可空 |

`created_at` 是当前购买时间事实；签收时间使用 `delivered_at`。订单关联一个用户和多个订单项。删除订单时其订单项通过外键 `CASCADE` 删除。

### OrderItem (`order_items`)

| 字段 | 类型 | 约束 |
|---|---|---|
| `id` | Integer | 主键 |
| `order_id` | Integer | 非空，外键 `orders.id`，删除订单时 `CASCADE`，有索引 |
| `product_id` | Integer | 非空，外键 `products.id`，删除商品时 `RESTRICT`，有索引 |
| `quantity` | Integer | 非空，`> 0` |
| `unit_price` | Numeric(12, 2) | 非空，`>= 0` |
| `store_key` | String(128) | 可空；非空时不得为空白；STORE 质保必须提供 |
| `warranty_provider` | Enum `BRAND` / `STORE` / `NONE` | 可空以表示历史/未知事实；数据库 CHECK 限制枚举值 |
| `warranty_months` | Integer | 可空以表示未知；非空时 `>= 0` |

订单项属于一个订单和一个商品，并可关联售后记录。签收时用于质保计算的起算时间来自 Order 的 `delivered_at`；购买时质保期限、责任主体和 STORE 稳定键保存在订单项。该表当前无创建/更新时间字段。

### AfterSalesCase (`after_sales_cases`)

| 字段 | 类型 | 约束 |
|---|---|---|
| `id` | Integer | 主键 |
| `user_id` | Integer | 非空，外键 `users.id`，删除用户时 `RESTRICT`，有索引 |
| `order_item_id` | Integer | 非空，外键 `order_items.id`，删除订单项时 `RESTRICT`，有索引 |
| `type` | `AfterSalesType` | 非空，数据库 CHECK 约束枚举值 |
| `reason` | String(1000) | 非空 |
| `status` | `AfterSalesStatus` | 非空，数据库 CHECK 约束枚举值 |
| `warranty_resolution` | `WarrantyResolution` | 可空；非空时数据库 CHECK 仅允许 `REPAIR`、`REPLACEMENT` |
| `refund_amount` | Numeric(12, 2) | 可空；非空时 `>= 0` |
| `created_at` | timezone-aware DateTime | 非空，数据库生成默认值 |
| `updated_at` | timezone-aware DateTime | 非空，数据库默认值并在 ORM 更新时刷新 |

售后记录关联发起用户和订单项。PostgreSQL 部分唯一索引 `uq_after_sales_cases_order_item_effective` 按 `order_item_id` 唯一约束 `PENDING`、`PROCESSING`、`COMPLETED` 记录；`REJECTED`、`CANCELLED` 不占用该有效记录约束。

### Conversation (`conversations`)

`id` Integer PK；`user_id` 非空 FK `users.id`，RESTRICT 且有索引；`status` 非空 `ConversationStatus`；`created_at`、`updated_at` 为带时区时间；`closed_at` 可空。PostgreSQL 与 SQLite 的部分唯一索引 `uq_conversations_user_active` 保证每个用户最多一个非 CLOSED 会话。

### Message (`messages`)

`id` Integer PK；`conversation_id` 非空 FK `conversations.id`，RESTRICT 且有索引；`sender_type` 非空 `MessageSenderType`；`content` 非空 Text 且 trim 后非空；`sequence_no` 为正整数；`created_at` 为带时区时间。`UNIQUE(conversation_id, sequence_no)` 保证会话内顺序唯一。Message 创建后无编辑或删除 Service/API。

### HandoffTicket (`handoff_tickets`)

`id` Integer PK；`conversation_id` 非空 FK `conversations.id`，RESTRICT 且唯一；`status` 非空 `HandoffStatus`；`reason` 非空 `HandoffReason`；`summary` 非空 Text 且 trim 后非空；`related_order_item_id`、`related_after_sales_case_id`、`support_agent_id` 为可空 RESTRICT FK 且有索引；`resolution_summary` 为可空 Text；`created_at` 为带时区时间，`accepted_at`、`closed_at` 可空。接单 Service 校验客服存在并绑定 `support_agent_id`；关闭 Service 要求提供非空 `resolution_summary`。

### SupportAgent (`support_agents`)

`id` Integer PK；`name` 非空 String(255)，数据库 CHECK 拒绝空白名称。客服记录只提供人工侧开发身份解析和工单 assignee 关联，不包含团队、角色或生产认证信息。

### AgentRun (`agent_runs`)

| 字段 | 类型 | 约束 |
|---|---|---|
| `id` | Integer | 主键，稳定 Run ID |
| `conversation_id` | Integer | 非空，外键 `conversations.id`，有索引 |
| `trigger_message_id` | Integer | 非空，外键 `messages.id`，唯一且有索引；由 Runtime 校验为本轮最新 USER Message |
| `provider` | String(100) | 非空 |
| `model` | String(200) | 可空 |
| `started_at` / `finished_at` | timezone-aware DateTime | 开始时间非空，结束时间可空 |
| `duration_ms` | Integer | 可空，Run 结束后记录总耗时 |
| `status` | `AgentRunStatus` | 非空 |
| `step_count` | Integer | 非空，默认 0 |
| `final_error_code` | String(100) | 可空 |
| `failure_step_no` | Integer | 可空，失败发生的逻辑 Step 编号 |
| `final_error_type` | String(50) | 可空，稳定错误分类 |
| `provider_attempt_count` | Integer | 非空；包含失败 Attempt |
| `tool_validation_count` | Integer | 非空；统计已完成校验，包含 UNKNOWN_TOOL，不含 NOT_RUN |
| `tool_execution_count` | Integer | 非空；统计真实 Tool dispatch 的逻辑次数 |
| `tool_retry_count` | Integer | 非空；统计 READ_ONLY 执行的额外 retry 次数 |
| `guard_trigger_count` | Integer | 非空；Guard Event 总数 |

一次 `AgentRuntime.process_turn()` 对应一个 Run。`trigger_message_id` 唯一约束保证一条 USER Message 至多关联一个 Run。Run 通过有序 `steps` 关系关联 AgentStep。

### AgentStep (`agent_steps`)

| 字段 | 类型 | 约束 |
|---|---|---|
| `id` | Integer | 主键 |
| `run_id` | Integer | 非空，外键 `agent_runs.id`，有索引 |
| `step_no` | Integer | 非空；与 `run_id` 组成唯一约束 |
| `started_at` / `finished_at` | timezone-aware DateTime | 非空 |
| `duration_ms` | Integer | 非空 |
| `status` | `AgentStepStatus` | `COMPLETED` 或 `FAILED` |
| `response_type` | `AgentStepType` | `FINAL_ANSWER`、`TOOL_CALL` 或 `FAILED` |
| `failure_reason` | String(100) | 可空，保存稳定错误码 |
| `evaluation_facts` | JSON | 可空；最终回答 Step 保存本 Turn Retrieved / Used Evidence IDs 与 retrieval methods，不保存 Knowledge 正文 |
| `output_message_id` | Integer | 可空，外键 `messages.id` |
| `confirmation_request_id` | Integer | 可空，外键 `confirmation_requests.id` |
| `handoff_ticket_id` | Integer | 可空，外键 `handoff_tickets.id` |

一个 Step 覆盖 Runtime 的一次逻辑 Provider 决策轮次，结束时间取可接受 Response 返回时；Provider 内部重试不增加 Step。Guard 等 Runtime 后续处理失败时，已接受的 Step 保持完成，Run 通过 `failure_step_no` 标出失败位置。Trace 不保存 `reasoning_content`、Prompt、完整 Tool 参数或 Tool 结果；ToolObservation 与最终 AgentStep 的 `evaluation_facts` 仅包含白名单投影。Final Answer Step 仅保存 `retrieved_document_ids`、`retrieved_chunk_ids`、`retrieved_evidence_ids`、`used_evidence_ids` 与 `retrieval_method`，不保存 Evidence 正文。

### `ProviderAttempt` (`provider_attempts`)

每一行代表一次真实 `LLMClient.generate()` 请求，包括失败和重试请求。字段包括 `run_id`、`step_no`、`attempt_no`、`provider`、可空 `requested_model`、`started_at`、`latency_ms`、`status`、可空 `error_type`、`finish_reason`、token usage、`provider_request_id` 和 `response_model`。`UNIQUE(run_id, step_no, attempt_no)` 保证尝试编号稳定。Provider 未提供的数据为 `null`；不保存认证信息或 `reasoning_content`。

### `ToolObservation` (`tool_observations`)

每个 Tool Proposal 一行，唯一关联 `run_id + step_no`。记录 `tool_name`、`side_effect`、`validation_status` / `validation_error_code`，以及独立的 `was_executed`、`execution_status`、`error_class`、`error_code`、`execution_latency_ms`、`execution_attempt_count` 和 `retry_count`。`evaluation_facts` 仅保存 Evaluator 所需的白名单结构化投影：有限的内部资源 ID / 枚举参数，以及订单状态、资格决策、售后状态、Knowledge ID、Handoff 状态等结果事实；排除自由文本原因 / 摘要、完整 Tool 参数、ToolResult 正文和 Knowledge 正文。`NOT_RUN` 表示 Runtime Guard 在参数校验前拒绝；`UNKNOWN_TOOL` 与 `INVALID_ARGUMENTS` 均不会计入真实 Tool Execution。READ_ONLY 重试计为一次逻辑执行和额外 retry。

### `GuardEvent` (`guard_events`)

记录一次 Guard 触发：`run_id`、`step_no`、`guard_type`、触发时间、可空 `error_code`，以及可空关联的 `provider_attempt_id`。Guard Event 表示触发事实；它与 `AgentRun.status` 分离，所以可查询到已恢复的 Guard 和最终 Run 结果。

### ConfirmationRequest (`confirmation_requests`)

`id` Integer PK；`conversation_id` 非空 FK `conversations.id`，RESTRICT 且有索引；`tool_name` 非空 String(100)、`summary` 非空 Text，均有非空白 CHECK；`arguments` 非空 JSON，保存 Tool Schema 校验和规范化后的固定参数；`status` 非空 `ConfirmationStatus`；`created_at` 为带时区时间，`resolved_at` 可空。CHECK 保证仅 `PENDING` 的 `resolved_at` 为空，其余终态不为空。PostgreSQL 与 SQLite 部分唯一索引 `uq_confirmations_conversation_pending` 保证一个会话同时最多一个 `PENDING` 请求。该实体属于 Runtime 安全状态，不是 Message。

## 枚举

- `OrderStatus`：`PENDING_PAYMENT`、`PAID`、`SHIPPED`、`DELIVERED`、`COMPLETED`、`CANCELLED`
- `AfterSalesType`：`REFUND`、`EXCHANGE`、`RETURN_REFUND`、`WARRANTY_SERVICE`
- `WarrantyResolution`：`REPAIR`、`REPLACEMENT`；普通售后与新建质保请求默认均为 `null`，仅表示人工最终确定的处理方式
- `AfterSalesStatus`：`PENDING`、`PROCESSING`、`COMPLETED`、`REJECTED`、`CANCELLED`
- `ConversationStatus`：`AGENT_ACTIVE`、`HANDOFF_PENDING`、`HUMAN_ACTIVE`、`CLOSED`
- `MessageSenderType`：`USER`、`AGENT`、`HUMAN`、`SYSTEM`
- `HandoffStatus`：`PENDING`、`PROCESSING`、`CLOSED`
- `HandoffReason`：`USER_REQUEST`、`MANUAL_REVIEW`、`AGENT_CANNOT_RESOLVE`、`KNOWLEDGE_INSUFFICIENT`、`TOOL_FAILURE`、`SYSTEM_ERROR`
- `ConfirmationStatus`：`PENDING`、`EXECUTED`、`CANCELLED`、`FAILED`
- `AgentRunStatus`：`RUNNING`、`COMPLETED`、`WAITING_CONFIRMATION`、`HANDED_OFF`、`FAILED`
- `AgentStepStatus`：`COMPLETED`、`FAILED`
- `AgentStepType`：`FINAL_ANSWER`、`TOOL_CALL`、`FAILED`
- `ProviderAttemptStatus`：`SUCCEEDED`、`FAILED`
- `ProviderErrorType`：`PROVIDER_ERROR`、`PROVIDER_TIMEOUT`、`INVALID_LLM_RESPONSE`
- `ToolValidationStatus`：`NOT_RUN`、`VALID`、`INVALID_ARGUMENTS`、`UNKNOWN_TOOL`
- `ToolExecutionStatus`：`NOT_EXECUTED`、`SUCCEEDED`、`BUSINESS_ERROR`、`TECHNICAL_ERROR`
- `ToolErrorClass`：`TOOL_VALIDATION_ERROR`、`TOOL_BUSINESS_ERROR`、`TOOL_TECHNICAL_ERROR`
- `RuntimeGuardType`：`MAX_STEPS`、`REPEATED_TOOL_CALL`、`MULTI_TOOL_RESPONSE`、`INVALID_LLM_RESPONSE`、`UNKNOWN_TOOL`、`INVALID_TOOL_ARGUMENTS`

SQLAlchemy 使用非原生 Enum 并创建数据库 CHECK 约束，数据库保存上述字符串值。

## 关系

```text
User 1 ── * Order 1 ── * OrderItem * ── 1 Product
User 1 ── * AfterSalesCase * ── 1 OrderItem
User 1 ── * Conversation 1 ── * Message
Conversation 1 ── 0..1 HandoffTicket
SupportAgent 1 ── * HandoffTicket
Conversation 1 ── * ConfirmationRequest（同时最多一个 PENDING）
USER Message 1 ── 0..1 AgentRun 1 ── * AgentStep
AgentRun 1 ── * ProviderAttempt / ToolObservation / GuardEvent
AgentStep ── 0..1 output Message / ConfirmationRequest / HandoffTicket
ProviderAttempt ── 0..1 GuardEvent
```

`orders.user_id`、`after_sales_cases.user_id` 是 RESTRICT；`order_items.order_id` 是 CASCADE；`order_items.product_id`、`after_sales_cases.order_item_id` 是 RESTRICT。ORM 暴露相应 `relationship`；订单删除时 ORM 对订单项启用 `all, delete-orphan`。

## 当前不包含

没有数据库版 PolicyDocument、完整 ToolAttempt / Tool 参数与结果、Eval Framework 或复杂 ApprovalRequest。Confirmation Execution 仅保存结构化状态与业务对象 ID；知识使用仓库 knowledge/ Markdown。

## 表创建与兼容升级

尚未使用 Alembic。执行 python -m app.db.init_db 会创建当前模型表（包括 AgentRun / AgentStep、T34 Observation、T35 Confirmation Execution 与 KnowledgeChunkIndex 表），在 PostgreSQL 安装 pgvector extension、确保 FTS/HNSW 索引存在，并调用 upgrade_legacy_schema() 处理兼容字段；它不是带版本号的迁移历史。兼容升级会为旧 SQLite/PostgreSQL 开发数据库补充 Handoff assignee 与 T35 因果关联字段，并创建相应索引。字段、约束及规则变更须同步更新本文件和相关测试。

兼容升级为已有 `agent_steps` 与 `tool_observations` 添加可空 JSON 字段 `evaluation_facts`，分别用于保存 T47 Evidence Attribution Trace 与 Evaluator 的最小白名单结构化事实；该升级可重复执行。兼容升级先新增 nullable `warranty_resolution`，将历史维修/换新类型合并为 `WARRANTY_SERVICE` 并分别写入 `REPAIR` / `REPLACEMENT`，已有 `WARRANTY_SERVICE` 保持原值，再收紧 `after_sales_type` 和 `warranty_resolution` CHECK。升级可重复执行。

T42 PostgreSQL 兼容升级为 Product 回填唯一 `knowledge_key` 并建立唯一索引，将旧 Product 的 `warranty_months` 复制到关联 OrderItem 后删除 Product 字段。历史正期限无法确定责任主体时保留 `warranty_provider = NULL`，旧 0 月期限映射为 `NONE`。无法从旧记录证明销售店铺，因此历史 `store_key` 保持为空。新 Product 的 `knowledge_key` 为非空唯一键。

## T35 Confirmation / Handoff Trace 关联

ConfirmationRequest 增加可空 source_agent_run_id 和 source_agent_step_no，指向提出 WRITE Proposal 的 AgentRun / Step。AgentStep 与 ToolObservation 保留 ConfirmationRequest ID；Proposal 仅创建 PENDING 请求，不算 WRITE Execution。

ConfirmationExecution 每个真实 Confirm Tool dispatch 最多一条，包含 confirmation_request_id、source_agent_run_id、tool_name、started_at、finished_at、duration_ms、SUCCEEDED / FAILED、结构化 error_class 与 error_code、最终 confirmation_status，以及可空 output_message_id、after_sales_case_id 和 handoff_ticket_id。该记录在业务事务提交后独立写入。普通售后成功时关联 AfterSalesCase 和 AGENT Message；质保执行时可关联 AfterSalesCase、HandoffTicket 和 SYSTEM Message。业务回滚不会留下成功 Observation，Confirm 等待用户的时间不计入 AgentRun latency。取消由 ConfirmationRequest.CANCELLED 表达，不创建虚假的 Tool Execution。

HandoffTicket 增加 origin 与来源关联：AGENT_CONTROL、CONFIRMATION_WORKFLOW 或 OTHER；可关联来源 AgentRun / Step、ConfirmationRequest 和 SYSTEM Message。Agent CONTROL 的 Ticket 归属于 AgentRun，确认后质保工作流创建的 Ticket 归属于 Confirmation Workflow，同时可反查 Proposal 的原 AgentRun。CONFIRMATION_WORKFLOW 创建 Ticket 不会把已结束的 AgentRun 改成 HANDED_OFF。
