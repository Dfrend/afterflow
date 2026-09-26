# 核心业务数据模型

本文以 `app/models/` 当前 SQLAlchemy 2.x 定义为准。

T13–T20 已按当前模型和 PostgreSQL 16 专项验收同步；Handoff 与售后实体生命周期独立，审核结论不表示实际履约。当前实现售后业务实体、SupportAgent、Conversation、Message、HandoffTicket 和 ConfirmationRequest；知识文档存于 Markdown 文件。Agent Runtime 本身不持久化 Turn、AgentRun 或 ToolCall。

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
| `name` | String(255) | 非空 |
| `brand` | String(100) | 可空 |
| `model` | String(100) | 可空 |
| `category` | String(100) | 非空 |
| `price` | Numeric(12, 2) | 非空，`>= 0` |
| `warranty_months` | Integer | 可空；非空时 `>= 0` |

商品关联多个订单项。品牌、型号及质保月数允许为空，以表达未知/历史数据；基础质保时长为商品数据，不代表完整品牌质保政策。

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

订单项属于一个订单和一个商品，并可关联售后记录。该表当前无创建/更新时间字段。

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

SQLAlchemy 使用非原生 Enum 并创建数据库 CHECK 约束，数据库保存上述字符串值。

## 关系

```text
User 1 ── * Order 1 ── * OrderItem * ── 1 Product
User 1 ── * AfterSalesCase * ── 1 OrderItem
User 1 ── * Conversation 1 ── * Message
Conversation 1 ── 0..1 HandoffTicket
SupportAgent 1 ── * HandoffTicket
Conversation 1 ── * ConfirmationRequest（同时最多一个 PENDING）
```

`orders.user_id`、`after_sales_cases.user_id` 是 RESTRICT；`order_items.order_id` 是 CASCADE；`order_items.product_id`、`after_sales_cases.order_item_id` 是 RESTRICT。ORM 暴露相应 `relationship`；订单删除时 ORM 对订单项启用 `all, delete-orphan`。

## 当前不包含

没有数据库版 `PolicyDocument`、Turn、AgentRun、ToolCall 或复杂 ApprovalRequest。知识使用仓库 `knowledge/` Markdown；当前 Runtime 仅持久化 ConfirmationRequest 安全状态，不持久化 Turn 或 ToolCall。

## 表创建与兼容升级

尚未使用 Alembic。执行 `python -m app.db.init_db` 会创建当前模型表并调用 `upgrade_legacy_schema()` 处理兼容字段；它不是带版本号的迁移历史。当前会为旧 SQLite/PostgreSQL 开发数据库补充 `handoff_tickets.support_agent_id` 和 `resolution_summary`，并创建 assignee 索引。字段、约束及规则变更须同步更新本文件和相关测试。

兼容升级先新增 nullable `warranty_resolution`，将历史维修/换新类型合并为 `WARRANTY_SERVICE` 并分别写入 `REPAIR` / `REPLACEMENT`，已有 `WARRANTY_SERVICE` 保持原值，再收紧 `after_sales_type` 和 `warranty_resolution` CHECK。升级可重复执行。
