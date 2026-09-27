# Afterflow 前端状态设计

## 1. 文档目的

本文记录 Afterflow Phase 4 已实现并冻结的状态呈现规则，说明前端如何解释服务端状态并决定 UI 行为。

本文是用户端和客服端共同遵循的前后端状态契约。

核心原则：

> 服务端状态是唯一事实来源。前端可以根据状态控制展示，但不能自行创造业务状态或推断业务结果。

---

## 2. 前端涉及的核心状态对象

第一版前端主要读取四组状态：

```text
Conversation
ConfirmationRequest
HandoffTicket
AfterSalesCase
```

它们相互关联，但语义独立。

不能把其中任意一个状态直接等价成另一个对象的状态。

例如：

```text
Conversation = CLOSED
HandoffTicket = CLOSED
AfterSalesCase = PROCESSING
```

是合法组合。

它表示客服会话已经结束，但真实维修/换新履约尚未完成。

---

## 3. Conversation 状态

### 3.1 AGENT_ACTIVE

产品语义：

```text
当前由 Agent 处理
```

用户端：

- 输入框可用；
- 可以发送 USER Message；
- 展示“智能客服”；
- 发送后等待 Agent 完整响应；
- 可以出现 PENDING Confirmation。

客服端：

- 通常不存在人工可操作 Handoff。

### 3.2 HANDOFF_PENDING

产品语义：

```text
Handoff 已成功创建
正在等待客服接单
```

用户端：

- 输入框仍可用；
- USER Message 正常持久化；
- 不运行 Agent；
- 显示“正在等待人工客服接入”；
- polling Conversation / Messages。

客服端：

- 对应 Handoff 通常为 `PENDING`；
- 可见“接单”操作。

### 3.3 HUMAN_ACTIVE

产品语义：

```text
客服已经接管当前 Conversation
```

用户端：

- 输入框可用；
- USER Message 正常保存；
- 不运行 Agent；
- 展示“人工客服已接入”；
- polling 新 HUMAN Message。

客服端：

- 当前 assignee 可以发送 HUMAN Message；
- 可以根据 Handoff/Case 状态执行人工业务操作。

### 3.4 CLOSED

产品语义：

```text
本次 Conversation 已结束
```

用户端：

- 输入框禁用；
- 不允许新增 USER Message；
- 显示“本次服务已结束”；
- 可以创建新的 Conversation。

客服端：

- 不允许新增 HUMAN Message；
- 不允许继续审核；
- 页面进入只读状态。

---

## 4. Confirmation 状态

### 4.1 PENDING

表示用户尚未决定是否授权执行副作用操作。

前端：

- 显示 Confirmation Card；
- “确认”可用；
- “取消”可用；
- 不显示“申请已创建”。

### 4.2 EXECUTED

表示用户确认且 Tool 已成功执行。

前端：

- Card 只读；
- 显示“已确认”；
- 展示服务端结果 Message；
- 不允许再次 confirm/cancel。

### 4.3 CANCELLED

表示用户主动取消或工作流将旧 Confirmation 清理。

前端：

- Card 只读；
- 显示“已取消”；
- 不允许再次执行。

### 4.4 FAILED

表示确认执行发生业务或执行失败。

前端：

- Card 只读；
- 显示“执行失败”；
- 展示允许暴露的安全说明；
- 不自动重试；
- 如需继续操作，应重新通过 Conversation 产生新的 Confirmation。

---

## 5. Confirmation 与 Conversation 组合

### AGENT_ACTIVE + PENDING Confirmation

允许组合。

表示：

```text
Agent 已提出待授权操作
Conversation 仍处于 Agent 阶段
```

### HANDOFF_PENDING / HUMAN_ACTIVE + PENDING Confirmation

正常流程中不应长期存在。

进入 Handoff 时后端会取消旧 PENDING Confirmation。

如果前端读取到异常组合：

```text
重新加载服务端状态
不允许继续执行旧 Confirmation
```

不能仅依据本地 Card 状态继续 confirm。

---

## 6. Handoff 状态

### 6.1 PENDING

表示尚未被客服接受。

通常对应：

```text
Conversation = HANDOFF_PENDING
support_agent_id = null
```

用户端：

```text
等待人工客服
```

客服端：

```text
允许尝试接单
```

### 6.2 PROCESSING

表示已有客服接受。

通常对应：

```text
Conversation = HUMAN_ACTIVE
support_agent_id != null
```

用户端：

```text
人工客服已接入
```

客服端：

- assignee 可以继续处理；
- 非 assignee 不可操作。

### 6.3 CLOSED

表示本次人工任务结束。

通常对应：

```text
Conversation = CLOSED
```

客服端进入只读。

---

## 7. Handoff 与 Conversation 一致性

正常映射：

```text
Handoff.PENDING
↔ Conversation.HANDOFF_PENDING

Handoff.PROCESSING
↔ Conversation.HUMAN_ACTIVE

Handoff.CLOSED
↔ Conversation.CLOSED
```

前端不负责修复不一致状态。

如果接口返回不一致：

```text
停止高风险操作
重新加载
显示通用错误
```

最终由后端保证事务一致性。

---

## 8. AfterSalesCase 状态

前端只展示后端已有状态。

### PENDING

表示申请已创建但尚未进入最终处理决定。

对于 Warranty：

```text
等待人工审核
```

### PROCESSING

表示业务已进入处理阶段。

如果 Warranty：

```text
PROCESSING + REPAIR
= 已决定进入维修处理

PROCESSING + REPLACEMENT
= 已决定进入换新处理
```

不得显示为履约完成。

### COMPLETED

只有后端真实存在该状态时才能显示完成。

当前质保人工审核流程不会因为 Handoff close 自动进入 COMPLETED。

### REJECTED

表示申请被拒绝。

### CANCELLED

表示申请已取消。

---

## 9. WarrantyResolution

仅：

```text
REPAIR
REPLACEMENT
null
```

解释规则：

```text
PENDING + null
= 等待质保审核

PROCESSING + REPAIR
= 已批准进入维修处理

PROCESSING + REPLACEMENT
= 已批准进入换新处理

REJECTED + null
= 质保未通过
```

前端不能自行补全不存在的处理结果。

---

## 10. 用户消息提交状态

发送 USER Message 时前端维护临时 UI 状态：

```text
idle
submitting
resolved
failed
```

这些只是前端请求状态，不是服务端业务状态。

### submitting

- 禁用当前发送按钮；
- 防止重复提交；
- 显示“正在发送/处理中”。

### resolved

- 使用服务端返回的 `user_message` 替换任何临时本地表示；
- 追加 `output_messages`；
- 更新 Conversation；
- 更新 Confirmation。

### failed

不能默认认为 USER Message 没有持久化。

因为后端可能已经先提交 USER Message，再发生 Agent Failure。

处理：

```text
重新 GET messages
```

再决定页面最终显示。

---

## 11. Agent 处理状态

只有：

```text
Conversation = AGENT_ACTIVE
```

且 USER Message POST 正在等待返回时，可以显示：

```text
智能客服正在处理
```

进入：

```text
HANDOFF_PENDING
HUMAN_ACTIVE
```

以后不得继续显示 Agent 正在处理。

---

## 12. Confirmation 提交状态

confirm/cancel 点击后使用临时 submitting 状态；期间禁用两个按钮、防止重复提交且不自动重试。

成功后从响应取得 conversation_id（confirm 从嵌套 confirmation 读取，cancel 从 ConfirmationRead 读取），依次重新读取：

- `GET /conversations/{conversation_id}`
- `GET /conversations/{conversation_id}/pending-confirmation`

以最新的 Conversation 与 pending Confirmation 状态刷新。confirm 响应里的 output_messages 用于显示本次执行结果，不包含 Conversation 状态。

失败后重新读取 Confirmation / Conversation，再决定界面；不要自动再次执行副作用操作。

## 13. Handoff 接单状态

客服点击 accept 后进入 accepting 并禁用按钮。成功后使用响应进入 PROCESSING。

失败或响应不确定时重新调用 `GET /support/handoffs`，不重复 accept，也不请求其他客服的 PROCESSING Ticket 详情：

- 如果本 Ticket 仍是 PENDING，展示操作失败；
- 如果本 Ticket 已由当前客服接管，队列会返回 PROCESSING，可继续处理；
- 如果 Ticket 已从本客服队列消失，提示“该工单已被其他客服接管或已不在待接单队列”。

只有当前客服的 PROCESSING Ticket 才可继续读取和操作详情。

## 14. 人工审核提交状态

以下操作都属于不可自动重试的副作用操作：

```text
manual warranty approve
manual warranty reject
warranty approve
warranty reject
close handoff
```

请求期间：

- 禁用对应操作；
- 防止重复提交。

失败后：

```text
重新读取 Handoff 和 AfterSalesCase
```

再决定可用操作。

---

## 15. Polling 范围

第一版人工阶段采用 REST + polling。

### 用户端

Conversation 为 HANDOFF_PENDING 或 HUMAN_ACTIVE 时周期性读取：

- `GET /conversations/{conversation_id}`
- `GET /conversations/{conversation_id}/messages`

用于发现客服接单、新 HUMAN Message 和 Conversation close。

### 客服端

周期读取：

- `GET /support/handoffs`；
- 当前客服有权访问的 `GET /support/handoffs/{ticket_id}`；
- 当前客服可读取的 messages endpoint。

队列只返回所有 PENDING 和当前客服自己的 PROCESSING。不得请求其他客服 PROCESSING Ticket 的详情。

## 16. Polling 停止条件

以下情况停止人工阶段 polling：

```text
Conversation = CLOSED
```

用户离开页面时也停止对应定时器。

Agent `AGENT_ACTIVE` 阶段不需要通过 polling 获取当前 Agent 回复，因为消息 POST 本身返回本次交互结果。

---

## 17. Polling 冲突处理

轮询结果可能与用户刚执行的本地请求同时返回。

处理原则：

> 后返回的服务端状态不一定代表更新状态，前端不能用纯请求完成顺序判断业务新旧。

第一版应优先使用实体的服务端状态重新渲染，而不是维护复杂乐观状态。

对于关键副作用操作，成功后主动重新加载相关资源。

---

## 18. 页面刷新恢复

所有关键流程必须可刷新恢复。业务状态只从服务端读取，不只保存在组件内存。

- 用户会话页读取 Conversation、Messages 和 pending-confirmation；
- 客服工作台先读取 Handoff 队列，恢复所有 PENDING 与当前客服自己的 PROCESSING，再读取当前选中 Ticket 的详情；
- 刷新后从响应重建 Conversation、Confirmation、Handoff、Case 与 assignee 状态。

前端本地状态只用于 loading、submitting、当前选中区域或表单草稿，不能成为业务事实来源。

## 19. Confirmation 恢复

当前 active Conversation 的待确认项通过正式只读接口恢复：

`GET /conversations/{conversation_id}/pending-confirmation`

响应为 `{"confirmation": null}` 或 `{"confirmation": ConfirmationRead}`。该查询校验 Conversation 所有权且不改变 Confirmation 状态。页面刷新及 confirm/cancel 成功后都重新读取 Conversation 和该接口，再以服务端最新状态渲染。

## 20. 状态来源优先级

开发版身份选项由 `GET /dev/identities` 提供，仅在 `APP_ENV=development` 可用。用户和客服分别用所选 ID 设置 `X-User-Id` 与 `X-Support-Agent-Id`；该接口不是身份认证。

业务状态来源优先级统一为：

服务端持久化状态 > 当前 API Response > 前端临时请求状态。

前端本地状态只描述 loading、submitting、selected tab 和 form draft，不能成为业务事实来源。

## 21. 禁止的前端推断

前端不得自行推断：

```text
质保是否过期
售后是否允许
Handoff 是否成功
Confirmation 是否执行
客服是否真正接单
Warranty 是否批准
Case 是否已经履约完成
```

必须读取服务端结果。

---

## 22. 错误类型展示

前端至少区分：

### 加载失败

例如 GET 请求失败。

允许：

```text
重新加载
```

### 普通业务拒绝

例如售后资格不满足。

展示后端业务说明，不自动重试。

### Agent Interaction Failure

USER Message 可能已经保存。

先同步 Message，再展示失败说明。

### 副作用操作失败

包括 Confirmation confirm、Handoff accept、人工审核等。

不自动重试，先重新加载相关实体。

---

## 23. 禁止自动重试的操作

第一版前端不得自动重试：

```text
POST /confirmations/{id}/confirm
Handoff accept
人工 Warranty approve/reject
MANUAL_REVIEW approve/reject
close handoff
任何创建售后 Case 的请求
```

原因是客户端无法单凭超时判断副作用是否已经成功提交。

---

## 24. 前端可重试的读取操作

以下读取失败可以由用户手动重试，必要时可做有限自动重试：

```text
GET orders
GET after-sales
GET conversations
GET messages
GET support handoffs
GET handoff detail
```

读取重试不得触发业务写入。

---

## 25. 状态驱动 UI 原则

所有操作按钮应该根据当前服务端状态决定是否展示。

示例：

```text
Conversation.CLOSED
→ 不显示发送按钮

Confirmation.PENDING
→ 显示确认/取消

Handoff.PENDING
→ 客服显示接单

Handoff.PROCESSING + 当前客服为 assignee
→ 显示 HUMAN 输入区

Warranty PENDING
→ 显示人工质保审核

Warranty PROCESSING / REJECTED
→ 不再显示质保审核按钮
```

前端隐藏按钮只是 UX 限制，后端仍必须保留最终权限和状态校验。

---

## 26. 第一版通信边界

第一版：

```text
HTTP REST
+
人工阶段 polling
```

不实现：

```text
SSE
WebSocket
Token Streaming
Message Queue
Push Notification
已读状态
typing indicator
```

后续只有在真实浏览器体验证明 REST + polling 不足时再演进。

---

## 27. 前端状态验收

至少验证：

1. 四种 Conversation 状态都能映射到正确 UI；
2. 四种 Confirmation 状态都能正确展示；
3. Handoff PENDING/PROCESSING/CLOSED 映射正确；
4. Warranty PENDING/PROCESSING/REJECTED 映射正确；
5. 页面刷新后状态不丢失；
6. Handoff 后 Agent UI 不继续运行；
7. HUMAN_ACTIVE 不误显示为 Agent 回复阶段；
8. USER Message 在 Agent Failure 后不会因前端假设而消失；
9. 副作用操作不会自动重试；
10. 两客服竞争接单后失败方会刷新到真实 assignee；
11. PENDING Warranty 时不能通过 UI 关闭 Handoff；
12. Handoff close 不会把 PROCESSING Warranty 显示成 COMPLETED；
13. 所有关键业务状态都以服务端为最终事实来源。
