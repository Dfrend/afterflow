# Afterflow 客服端交互设计

## 1. 文档目的

本文记录 Afterflow Phase 4 已实现并冻结的最小人工客服工作台页面和交互行为。

客服端只负责当前已实现的 Handoff 接管、同一 Conversation 对话、MANUAL_REVIEW 和质保审核，不扩展为完整客服平台。

统一状态规则见 `frontend-state-design.md`。

---

## 2. 客服端信息架构

最小结构：

```text
/support
├─ Handoff 队列
└─ Handoff 处理页
```

当前不建设：

- 客服团队；
- 自动分配；
- 技能组；
- SLA；
- 班次；
- 在线状态；
- 复杂权限管理；
- 多级审核；
- 申诉系统。

---

## 3. 开发客服身份

前端调用 `GET /dev/identities` 获取 `support_agents` 列表，并展示每项的 `id` 与 `name` 供客服选择。

选择后的 ID 用于后续人工 API 的 `X-Support-Agent-Id` Header。该接口只在 `APP_ENV=development` 时可用；此身份发现能力只用于开发和测试，不代表生产认证。

## 4. Handoff 队列

调用 `GET /support/handoffs`。

队列返回：

- 所有 `PENDING` Handoff；
- 当前客服自己的 `PROCESSING` Handoff。

队列不返回其他客服的 `PROCESSING` 或任何 `CLOSED` Handoff。列表展示响应提供的 ticket id、status、reason、summary、created_at、关联资源 ID 和 assignee。队列中的可见状态为 `PENDING` 与当前客服自己的 `PROCESSING`。

## 5. Handoff 列表语义

### PENDING

等待客服接单；任何已验证的客服身份都可以尝试接单。

### PROCESSING

队列中的处理中 Ticket 必定由当前客服接管，当前客服可以继续处理。其他客服正在处理的 Ticket 不会出现在本客服队列中，也不能读取其详情。

### CLOSED

CLOSED Ticket 不属于队列。当前 assignee 可从关闭操作响应获知最终状态；关闭后的 Ticket 详情仍按既有 assignee 权限读取。

## 6. Handoff 详情页结构

页面分为：

```text
会话区域
业务上下文区域
人工操作区域
```

三个区域可以同时存在，但人工操作区必须根据当前服务端状态动态决定可用动作。

---

## 7. 会话区域

展示 Handoff 对应 Conversation 中已经持久化的完整用户可见历史：

- USER；
- AGENT；
- SYSTEM；
- HUMAN。

客服可以看到 Agent 已经向用户展示的最终回复、Handoff 摘要以及关联的订单、商品和售后事实。已经通过 AGENT Message 告知用户的排查结果自然存在于会话历史中。

系统不持久化 Agent 内部 Tool 调用、参数、ToolResult 或重试轨迹；客服页面不展示这些内部记录。

## 8. 业务上下文区域

展示 Handoff reason、summary、status、Conversation status、support_agent、related_order_item、related_order 和 related_after_sales_case。

如果存在 OrderItem，Handoff 详情直接提供 `related_order_item` 和 `related_order`。使用响应展示商品、品牌、型号，以及订单 `status`、`created_at`、`paid_at`、`shipped_at` 和 `delivered_at`。

客服端不调用用户订单 API，也不通过 `X-User-Id` 模拟用户读取订单。

如果存在 AfterSalesCase，展示类型、状态、reason 和 warranty_resolution。前端不得自行计算新的资格结论。

## 9. 接单

当：

```text
Handoff.status == PENDING
```

显示：

```text
接单
```

调用：

```text
POST /support/handoffs/{ticket_id}/accept
```

成功后：

```text
Ticket → PROCESSING
Conversation → HUMAN_ACTIVE
support_agent_id → 当前客服
```

页面立即切换为人工处理状态。

---

## 10. 接单并发

多个客服可能同时看到同一 PENDING Handoff。前端不能假设点击按钮即可成功。

接单失败或响应不确定后，不重试接单、不读取该 Ticket 详情，重新加载 `GET /support/handoffs`：

- 如果 Ticket 仍为 PENDING，展示错误并允许用户决定是否再次操作；
- 如果 Ticket 已由其他客服接管，它将从本客服队列消失；可以提示“该工单已被其他客服接管”，不查询或展示具体客服身份；
- 如果本客服已成功接单但响应丢失，该 Ticket 会以本客服 PROCESSING 状态留在队列中。

并发最终结果以服务端为准。

## 11. HUMAN Message

当前客服是 assignee 且：

```text
Ticket = PROCESSING
Conversation = HUMAN_ACTIVE
```

时允许发送 HUMAN Message。

调用：

```text
POST /support/handoffs/{ticket_id}/messages
```

成功后消息追加到同一 Conversation。

客服端通过 polling 获取用户后续 USER Message。

---

## 12. 人工操作区的显示原则

人工操作区不能固定展示全部按钮。

必须根据以下服务端事实决定：

```text
Handoff.reason
Handoff.status
Conversation.status
support_agent_id
related_after_sales_case
AfterSalesCase.type
AfterSalesCase.status
warranty_resolution
```

前端按钮状态只用于减少无效操作，最终业务约束仍由后端负责。

---

## 13. 普通人工咨询

当 Handoff 原因属于：

```text
USER_REQUEST
KNOWLEDGE_INSUFFICIENT
AGENT_CANNOT_RESOLVE
```

并且不存在待审核质保任务时，客服主要操作是：

```text
与用户沟通
→ 填写 resolution_summary
→ 关闭 Handoff
```

调用：

```text
POST /support/handoffs/{ticket_id}/close
```

---

## 14. 已存在质保申请的审核

当：

```text
related_after_sales_case.type == WARRANTY_SERVICE
related_after_sales_case.status == PENDING
```

展示：

```text
质保审核
```

允许三个业务决定：

```text
批准维修
批准换新
拒绝质保
```

---

## 15. 批准维修

客服填写：

```text
review_note
```

选择：

```text
REPAIR
```

调用：

```text
POST /support/handoffs/{ticket_id}/warranty/approve
```

成功结果：

```text
AfterSalesCase.status = PROCESSING
warranty_resolution = REPAIR
```

页面更新 Case 信息并保留 HUMAN 对话能力。

---

## 16. 批准换新

客服填写：

```text
review_note
```

选择：

```text
REPLACEMENT
```

调用同一个 approve API。

成功结果：

```text
AfterSalesCase.status = PROCESSING
warranty_resolution = REPLACEMENT
```

---

## 17. 拒绝质保

客服填写：

```text
review_note
```

调用：

```text
POST /support/handoffs/{ticket_id}/warranty/reject
```

成功结果：

```text
AfterSalesCase.status = REJECTED
warranty_resolution = null
```

页面继续保持当前人工会话，直到客服显式关闭 Handoff。

---

## 18. 审核决定与 Handoff 关闭分离

人工审核完成后：

```text
Handoff 不自动关闭
```

客服可以继续通过 HUMAN Message 向用户解释结果。

完成沟通后再：

```text
填写 resolution_summary
→ close
```

这是两个独立动作。

---

## 19. MANUAL_REVIEW

当：

```text
Handoff.reason == MANUAL_REVIEW
related_after_sales_case == null
```

表示自动规则无法确定基础质保资格。

页面显示：

```text
人工资格核实
```

允许：

```text
核实通过
核实不通过
```

---

## 20. MANUAL_REVIEW 核实通过

客服填写核实原因，调用：

```text
POST /support/handoffs/{ticket_id}/manual-warranty/approve
```

成功后：

```text
创建 WARRANTY_SERVICE / PENDING
Ticket 关联新 Case
```

页面刷新后自动进入“已存在待审核质保申请”的交互状态。

随后继续：

```text
REPAIR
REPLACEMENT
REJECT
```

之一。

---

## 21. MANUAL_REVIEW 核实不通过

客服如需向用户解释，应先发送 HUMAN Message。

随后填写拒绝说明，调用：

```text
POST /support/handoffs/{ticket_id}/manual-warranty/reject
```

成功后：

```text
不创建 AfterSalesCase
Ticket = CLOSED
Conversation = CLOSED
```

这是终止性操作。

成功后页面进入只读关闭状态，不再提供发送或审核按钮。

---

## 22. 关闭 Handoff

正常关闭需要：

```text
resolution_summary
```

调用：

```text
POST /support/handoffs/{ticket_id}/close
```

仅当后端允许关闭时展示可用操作。

如果存在：

```text
WARRANTY_SERVICE / PENDING
```

则不应展示可用的“关闭”按钮。

避免出现：

```text
质保仍等待人工审核
但客服任务已经结束
```

---

## 23. 关闭的业务语义

关闭后：

```text
HandoffTicket = CLOSED
Conversation = CLOSED
```

但是关联售后可能保持：

```text
AfterSalesCase = PROCESSING
warranty_resolution = REPAIR | REPLACEMENT
```

这是合法状态。

客服端不得把关闭 Handoff 解释为：

```text
维修已完成
换新已完成
```

---

## 24. Polling

人工阶段第一版使用 REST + polling。客服端周期性读取：

- `GET /support/handoffs`：所有 PENDING 与当前客服自己的 PROCESSING；
- `GET /support/handoffs/{ticket_id}`：当前客服有权查看的 Ticket 详情；
- `GET /support/handoffs/{ticket_id}/messages`：当前客服可操作会话的最新消息。

用于发现用户新消息、当前客服工单的状态/Case 变化，以及 PENDING Ticket 是否从队列消失。不得轮询或读取其他客服 PROCESSING Ticket。

## 25. 人工操作提交状态

以下操作提交期间必须禁用对应按钮，避免重复点击：

```text
accept
send HUMAN message
manual warranty approve/reject
warranty approve/reject
close
```

WRITE/CONTROL 操作失败后不自动重试。

失败后重新加载服务端状态，再决定是否允许用户再次操作。

---

## 26. 客服端页面刷新恢复

刷新后先调用 `GET /support/handoffs` 恢复队列。当前客服自己的 PROCESSING Ticket 会继续返回；从队列选择 Ticket 后调用 `GET /support/handoffs/{ticket_id}` 恢复 Handoff、Conversation、Messages、related_order_item、related_order、related_after_sales_case 和 assignee。

不能依赖前端内存决定当前客服是否为 assignee、是否还能审核、Case 是否已处理或 Handoff 是否已关闭。其他客服 PROCESSING 和 CLOSED Ticket 不会从队列恢复。

## 27. 客服端验收

至少验证：

1. 可以选择开发客服身份；
2. 可以查看 Handoff 队列；
3. 可以打开 Handoff 详情；
4. 可以查看 Agent 之前的 Conversation 历史；
5. PENDING Handoff 可以接单；
6. 两个客服竞争时只有一个最终接管；
7. 非 assignee 不显示可用人工操作；
8. assignee 可以发送 HUMAN Message；
9. 可以批准 `REPAIR`；
10. 可以批准 `REPLACEMENT`；
11. 可以拒绝 Warranty；
12. MANUAL_REVIEW approve 可以创建 PENDING Warranty Case；
13. MANUAL_REVIEW reject 会终止并关闭会话；
14. PENDING Warranty 不允许关闭 Handoff；
15. 审核完成后可以继续 HUMAN 沟通；
16. close 后 Conversation/Handoff 均进入 CLOSED；
17. close 不会把 AfterSalesCase 修改为 COMPLETED；
18. 页面刷新后所有操作状态能从服务端恢复。
