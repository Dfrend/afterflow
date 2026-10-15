# Tool System 设计

本文定义 Afterflow Agent Tool System 的结构、执行边界和第一批 Tool。

Tool 是 Agent Runtime 与现有业务 Service 之间的适配层。Tool 不直接访问 Repository、ORM 或数据库，也不复制确定性业务规则。

当前实现注册八个 READ_ONLY Tool（含 `get_related_knowledge` 与 `search_knowledge`）、需显式确认的 `create_self_service_case` 和 `submit_warranty_service` WRITE Tool，以及唯一 CONTROL Tool `request_handoff`。Runtime 提议阶段只保存 ConfirmationRequest；确认 API 用冻结参数执行普通售后或质保工作流。其他 WRITE/CONTROL Tool 尚未实现。

---

## 1. 总体结构

```text
LLM
 ↓
Tool Call
 ↓
AgentRuntime
 ↓
ToolRegistry
 ↓
Tool
 ↓
Service
 ↓
Repository / Knowledge
```

Tool 负责：

* 向 LLM 暴露可理解的能力；
* 校验 Tool 参数；
* 将 Runtime 注入的可信上下文传给 Service；
* 将 Service 结果转换为适合 LLM 使用的结构化结果。

---

## 2. Tool 基本定义

每个 Tool 至少包含：

```text
name
description
input_schema
side_effect
requires_confirmation
terminal_on_success
execute()
```

概念接口：

```text
execute(
    context: ToolContext,
    arguments: validated arguments
) -> ToolResult
```

`input_schema` 使用明确的结构化 Schema，不接受任意 JSON。

---

## 3. ToolDefinition

暴露给 LLM 的 ToolDefinition 只包含：

```text
name
description
input_schema
```

以下内容属于 Runtime 内部元数据，不依赖 LLM 判断：

```text
side_effect
requires_confirmation
terminal_on_success
execute()
```

LLM 可以提出 Tool Call，但是否真正执行由 Runtime 决定。

---

## 4. ToolContext

ToolContext 由 Runtime 创建。

第一阶段至少包含：

```text
user_id
conversation_id
```

这些可信字段不能由 LLM 参数提供或覆盖。

例如：

```text
LLM:
get_order(order_id=10)

Runtime:
user_id = 当前 Conversation 所属用户

Tool:
OrderService.get_user_order(
    order_id=10,
    user_id=context.user_id
)
```

---

## 5. ToolResult

Tool 不向 LLM 返回 ORM 实体或 Python Exception。

统一返回结构化结果。

成功：

```json
{
  "success": true,
  "data": {}
}
```

业务失败：

```json
{
  "success": false,
  "error": {
    "code": "ORDER_NOT_FOUND",
    "message": "订单不存在"
  }
}
```

业务异常转换为 ToolResult。

未知技术异常由 Runtime 按异常策略处理，不向 LLM 暴露 traceback。

---

## 6. Tool 类型

第一阶段使用三类：

```text
READ_ONLY
WRITE
CONTROL
```

### READ_ONLY

只读取业务事实，不产生业务副作用。

默认：

```text
requires_confirmation = false
terminal_on_success = false
```

### WRITE

创建或修改业务数据。

是否需要确认由 Tool metadata 明确指定。

当前面向用户的业务写操作均要求确认。

### CONTROL

改变 Agent / Conversation 流程，例如 Handoff。

不等同于普通业务写操作。

---

## 7. ToolRegistry

ToolRegistry 负责：

```text
register(tool)
get(tool_name)
list_definitions()
execute(tool_name, context, arguments)
```

职责：

* 管理 Tool 注册；
* 向 ContextBuilder 提供 ToolDefinition；
* 查找 Tool；
* 执行参数 Schema 校验；
* 调用对应 Tool。

AgentRuntime 不使用大量 `if tool_name == ...` 分支实现工具路由。

---

## 8. 第一批 READ_ONLY Tool

第一阶段 Agent Runtime Core 优先实现只读 Tool：

```text
list_user_orders
get_order
get_product

list_after_sales_cases
get_after_sales_case
check_after_sales_eligibility

get_related_knowledge
```

---

## 9. list_user_orders

输入：

```json
{}
```

内部调用：

```text
OrderService.list_user_orders(context.user_id)
```

输出至少包含：

```text
order id
order status
created_at
delivered_at
total_amount
order items
product id
product name
brand
model
quantity
unit price
```

用于帮助 Agent 定位用户提到的订单和商品。

---

## 10. get_order

输入：

```json
{
  "order_id": 10
}
```

内部调用：

```text
OrderService.get_user_order(
    order_id,
    context.user_id
)
```

输出订单详情、时间状态和订单项；每个订单项包含 `store_key`、`warranty_provider`、`warranty_months`，商品信息包含 `knowledge_key`。这些购买事实来自经 Service 校验的用户订单。

用户身份不能作为 Tool 参数。

---

## 11. get_product

输入：

```json
{
  "product_id": 3
}
```

内部调用：

```text
ProductService.get_product(product_id)
```

输出：

```text
id
knowledge_key
name
brand
model
category
price
```

---

## 12. list_after_sales_cases

输入：

```json
{}
```

内部调用：

```text
AfterSalesService.list_user_cases(context.user_id)
```

输出用户现有售后记录及必要商品信息。

---

## 13. get_after_sales_case

输入：

```json
{
  "case_id": 30
}
```

内部调用：

```text
AfterSalesService.get_user_case(
    case_id,
    context.user_id
)
```

输出售后类型、状态、原因、相关订单商品及质保最终处理方式等信息。

---

## 14. check_after_sales_eligibility

输入：

```json
{
  "order_item_id": 21,
  "after_sales_type": "WARRANTY_SERVICE"
}
```

`after_sales_type` 仅允许：

```text
REFUND
EXCHANGE
RETURN_REFUND
WARRANTY_SERVICE
```

内部调用：

```text
AfterSalesService.check_eligibility(...)
```

普通售后输出 `decision`、`reason`。`WARRANTY_SERVICE` 输出：

```text
warranty_period_status: ACTIVE | EXPIRED | UNKNOWN
warranty_expires_at: ISO 8601 时间或 null
application_eligibility: ALLOW | DENY | MANUAL_REVIEW
application_reason: 可读原因
```

其中：

```text
ALLOW
DENY
MANUAL_REVIEW
```

基础质保期状态与能否再次申请是两个独立结论。例如已有有效申请时，`application_eligibility=DENY` 可与 `warranty_period_status=ACTIVE` 同时出现。Agent 只解释 Service 结果，不根据签收时间或质保月数自行计算。

---

## 15. get_related_knowledge

输入可以指定 `product_id`，或指定 `order_item_id` 获取已验证的购买上下文；也可不指定对象而只查询 PLATFORM 文档。两种 ID 仅用于经 Service 加载业务对象，Knowledge 身份始终使用稳定 Scope Key。

```json
{
  "order_item_id": 42,
  "knowledge_type": "SERVICE_INFO"
}
```

`knowledge_type` 支持 `POLICY`、`PRODUCT_INFO`、`USER_GUIDE`、`TROUBLESHOOTING`、`SERVICE_INFO`、`FAQ`。

使用 `product_id` 时，Tool 经 ProductService 读取商品，并使用其 `knowledge_key` 匹配 PRODUCT Scope。使用 `order_item_id` 时，Tool 经 OrderService 校验订单归属，并使用已验证 OrderItem 的 `store_key` 匹配 STORE Scope；LLM 不得提供自己的 Store Key。

文档 Front Matter 使用 `knowledge_type`、可选 `topic`、`scope`、`scope_key`。Tool 将匹配文档切为 Chunk，并返回 `KnowledgeEvidence[]`：每项包含 `evidence_id=document_id:chunk_id`、`document_id`、`chunk_id`、`title`、`heading`、`content`、metadata、`retrieval_method` 与可选 `retrieval_score`。确定性查询的 `retrieval_method` 为 `METADATA`。知识正文用于检索和解释，不能覆盖结构化 Business Data 或 Service 结论。

---

## 16. Action Tool

当前已实现两个需确认的 Action Tool 与一个 terminal CONTROL Tool `request_handoff`：

```text
create_self_service_case
submit_warranty_service
```

---

## 17. create_self_service_case

Metadata：

```text
side_effect = WRITE
requires_confirmation = true
terminal_on_success = false
```

输入：

```json
{
  "order_item_id": 21,
  "after_sales_type": "RETURN_REFUND",
  "reason": "用户不再需要该商品"
}
```

类型仅允许：

```text
REFUND
EXCHANGE
RETURN_REFUND
```

内部调用：

```text
AfterSalesService.create_self_service_case(...)
```

未经 ConfirmationRequest 明确确认不得执行。

确认摘要由 `OrderService.get_user_order_item()` 返回的归属订单商品及已校验的类型、原因构成，不使用 LLM 自由描述。成功结果序列化 `id`、`order_item_id`、`type`、`status` 等必要字段；Service 拒绝与重复申请转为结构化 ToolResult。

---

## 18. submit_warranty_service

Metadata：

```text
side_effect = WRITE
requires_confirmation = true
terminal_on_success = true
```

它表示一个完整业务动作：

```text
创建 WARRANTY_SERVICE
+
创建 HandoffTicket
+
Conversation → HANDOFF_PENDING
```

输入至少包含：

```text
order_item_id
reason
handoff_summary
```

该流程应由独立 Workflow/Application Service 保证一致性。

Tool 不直接组合 Repository 写操作。

当前由 `WarrantyWorkflowService` 组合 `AfterSalesService.create_warranty_case()` 与 `HandoffService.request_handoff()`；确认执行的外层事务一起提交质保单、HandoffTicket、Conversation 状态、Confirmation 终态和 SYSTEM 消息。提议摘要复用 Service 资格结果：`MANUAL_REVIEW` 明确提示只转人工，`DENY` 不建立待确认申请。执行时再次校验资格；`ALLOW` 创建质保单并转人工，`MANUAL_REVIEW` 只转人工，`DENY` 不创建。成功后 Runtime 不再调用 LLM 继续业务决策。

---

## 19. request_handoff

Metadata：

```text
side_effect = CONTROL
requires_confirmation = false
terminal_on_success = true
```

输入：

```text
reason
summary
```

Tool Schema 允许模型提供的 reason 限制为：

```text
USER_REQUEST
AGENT_CANNOT_RESOLVE
KNOWLEDGE_INSUFFICIENT
```

`MANUAL_REVIEW` 由已经确认的质保工作流产生，不是该 Tool 的合法输入；`TOOL_FAILURE` 与 `SYSTEM_ERROR` 当前不会由 Runtime 自动发起。Tool 只接收 `reason` 和非空 `summary`，用户和 Conversation ID 由 ToolContext 注入，不接受 LLM 提供资源 ID。

内部调用 `HandoffWorkflowService.request_handoff(...)`：同一事务清理旧 PENDING Confirmation、创建 Ticket、切换 Conversation 并写入 SYSTEM 通知。成功时 Runtime 返回已持久化通知并立即停止 Agent Loop。

---

## 20. Confirmation

如果：

```text
requires_confirmation = true
```

Runtime 只完成：

```text
Tool 查找
→ 参数 Schema 校验
→ 参数规范化
→ 创建 ConfirmationRequest
```

此时不能执行 Tool。

用户通过确认 API 后，Runtime 使用 ConfirmationRequest 中保存的：

```text
tool_name
validated arguments
```

执行原 Tool。

前端确认时不能重新提交业务参数。

当前 confirm API 经受控执行服务处理 `create_self_service_case` 或 `submit_warranty_service`，成功标记 `EXECUTED`，业务失败标记 `FAILED`，同时保存用户可见结果。质保成功后保存 SYSTEM Message 并切换到 `HANDOFF_PENDING`。取消 API 执行 `PENDING → CANCELLED`，不调用 Tool。未注册的其他写 Tool 仍返回 `CONFIRMATION_EXECUTION_UNAVAILABLE`。

---

## 21. Tool Error

Tool 参数 Schema 错误：

```text
→ 返回结构化 validation error
→ 允许 LLM 修正
```

Service 业务异常：

```text
→ ToolResult.error
→ 不自动重试
```

READ_ONLY 技术异常：

```text
→ Runtime 可有限重试
```

WRITE / CONTROL：

```text
→ 不自动重试
```

---

## 22. Knowledge Tools / Retrieval

T46 已在 Agent Tool 层统一确定性 metadata 查询与 Retrieval Core：

```text
search_knowledge
```

作为 READ_ONLY Retrieval Tool。

已实现链路：

```text
Agent
→ search_knowledge
→ Retrieval Layer
→ Vector / Hybrid Search
→ relevant chunks
→ Agent LLM 生成最终答案
```

Tool 只负责 Retrieval，不在 Tool 内再次构建完整回答。`search_knowledge` 接收 query、可选 Knowledge Type / Topic、Top-K 及有限 `search_scope=CONTEXT|PLATFORM|STORE`；可信 Scope Filter 从成功的 Business Product/Order Result 派生（不从 Knowledge 正文或 Evidence 建立身份），不让模型自行构造 Product / Store Key。

`get_related_knowledge` 和 `search_knowledge` 共用 Evidence Contract：

```text
get_related_knowledge
= metadata 精确获取知识

search_knowledge
= 自然语言词法 / 向量 / Hybrid 检索
```

Tool 名称表达业务能力，不使用 `RAG_Tool` 作为对 LLM 暴露的能力名。

---

## 23. 当前阶段不做

暂不实现：

```text
Tool Chain
并行 Tool Call
异步 Tool Executor
动态 Tool 下载
MCP
ToolCall 持久化
复杂 Tool 权限系统
多 Agent Tool 隔离
```

第一阶段优先保证 Tool → Service 边界清晰、Schema 明确、执行安全。


### T50.6 Scope Guard

CONTEXT搜索要求可信PRODUCT；STORE搜索要求经本人订单验证的STORE；缺失返回 `KNOWLEDGE_SCOPE_REQUIRED`，不调用Retrieval。PLATFORM模式仅能选择固定afterflow平台，不接受自由Key。Runtime在本轮成功Business结果中选取唯一一致的商品/购买Scope组，切换身份前清旧值，多组或失败结果不保留商品Scope。Core作为第二层保护拒绝空Scope列表。确定性get_related_knowledge仍经Service解析ID，但其Evidence不授予后续搜索身份。详细契约见 `docs/product/SERVICE_CONTRACTS.md` 的T50.6节。
