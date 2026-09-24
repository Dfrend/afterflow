# 核心业务数据模型

本文以 `app/models/` 当前 SQLAlchemy 2.x 定义为准。当前只实现五个核心业务实体；知识文档存于 Markdown 文件，Agent Runtime 实体尚未实现。

## 实体与字段

### User (`users`)

| 字段 | 类型 | 约束 |
|---|---|---|
| `id` | Integer | 主键 |
| `name` | String(255) | 非空 |

用户关联多个订单和售后记录；数据库中没有 Thread 关系。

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

## 枚举

- `OrderStatus`：`PENDING_PAYMENT`、`PAID`、`SHIPPED`、`DELIVERED`、`COMPLETED`、`CANCELLED`
- `AfterSalesType`：`REFUND`、`EXCHANGE`、`RETURN_REFUND`、`WARRANTY_SERVICE`
- `WarrantyResolution`：`REPAIR`、`REPLACEMENT`；普通售后与新建质保请求默认均为 `null`，仅表示人工最终确定的处理方式
- `AfterSalesStatus`：`PENDING`、`PROCESSING`、`COMPLETED`、`REJECTED`、`CANCELLED`

SQLAlchemy 使用非原生 Enum 并创建数据库 CHECK 约束，数据库保存上述字符串值。

## 关系

```text
User 1 ── * Order 1 ── * OrderItem * ── 1 Product
User 1 ── * AfterSalesCase * ── 1 OrderItem
```

`orders.user_id`、`after_sales_cases.user_id` 是 RESTRICT；`order_items.order_id` 是 CASCADE；`order_items.product_id`、`after_sales_cases.order_item_id` 是 RESTRICT。ORM 暴露相应 `relationship`；订单删除时 ORM 对订单项启用 `all, delete-orphan`。

## 当前不包含

没有数据库版 `PolicyDocument`、Thread、Turn、Message、ToolCall、ApprovalRequest 或 HandoffTicket。知识使用仓库 `knowledge/` Markdown；Agent Runtime 数据模型留待后续阶段。

## 表创建与兼容升级

尚未使用 Alembic。执行 `python -m app.db.init_db` 会创建当前模型表并调用 `upgrade_legacy_schema()` 处理旧版 PostgreSQL schema；它不是带版本号的迁移历史。字段、约束及规则变更须同步更新本文件和相关测试。

兼容升级先新增 nullable `warranty_resolution`，将历史维修/换新类型合并为 `WARRANTY_SERVICE` 并分别写入 `REPAIR` / `REPLACEMENT`，已有 `WARRANTY_SERVICE` 保持原值，再收紧 `after_sales_type` 和 `warranty_resolution` CHECK。升级可重复执行。
