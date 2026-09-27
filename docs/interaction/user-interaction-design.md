# Afterflow 用户端交互设计

## 1. 文档目的

本文记录 Afterflow Phase 4 已实现并冻结的用户端页面结构和交互行为。

本文只描述 User 视角，不定义客服端人工审核界面。Conversation、Confirmation、Handoff 和售后状态的统一前端状态规则见 `frontend-state-design.md`。

---

## 2. 用户端信息架构

用户端最小导航：

```text
/user
├─ 我的订单
├─ 售后记录
└─ 智能客服
```

当前阶段不建设：

- 商品商城；
- 购物车；
- 支付；
- 地址管理；
- 物流中心；
- 用户资料中心。

---

## 3. 开发身份选择

前端调用 `GET /dev/identities` 获取 `users` 列表，并展示每项的 `id` 与 `name` 供用户选择。

选择后的 User ID 保存在浏览器会话中，后续用户 API 自动携带 `X-User-Id`。身份发现接口只在 `APP_ENV=development` 时可用，是测试和演示入口，不模拟正式登录系统。

## 4. 我的订单

### 4.1 订单列表

页面展示当前用户订单。

每条订单至少展示：

- order id；
- 订单状态；
- 创建时间；
- 商品概要；
- 总金额。

点击订单进入订单详情。

### 4.2 订单详情

展示：

- 订单状态；
- 创建时间；
- 支付时间；
- 发货时间；
- 签收时间；
- OrderItem 列表。

每个订单商品至少展示：

- 商品名称；
- 品牌；
- 型号；
- 数量；
- 单价；
- 基础质保月份。

商品操作区提供：

```text
申请普通售后
咨询智能客服
```

不得提供 `WARRANTY_SERVICE` 的直接结构化提交入口。

---

## 5. 页面普通售后

页面普通售后只支持：

```text
REFUND
EXCHANGE
RETURN_REFUND
```

用户选择：

- 售后类型；
- 原因。

提交后直接调用普通售后 API。

结果分为：

```text
申请成功
业务规则拒绝
请求失败
```

页面路径不经过 Agent，也不创建 ConfirmationRequest。

页面只能提交用户明确选择的普通售后类型，不得自行推导质保服务。

---

## 6. 售后记录

售后记录页展示当前用户 AfterSalesCase。

每条至少显示：

- 售后类型；
- 商品；
- 状态；
- 创建时间；
- `warranty_resolution`（存在时）。

### 6.1 普通售后

按照后端状态原样表达，不自行推断真实退款或物流结果。

### 6.2 质保售后

质保状态至少按以下语义展示：

```text
PENDING
= 已提交，等待人工审核

PROCESSING + REPAIR
= 已决定进入维修处理

PROCESSING + REPLACEMENT
= 已决定进入换新处理

REJECTED
= 质保申请未通过
```

不得将 `PROCESSING` 展示为“维修完成”或“换新完成”。

---

## 7. 智能客服入口

进入智能客服时：

```text
检查当前用户是否存在非 CLOSED Conversation
```

如果存在：

```text
继续当前 Conversation
```

如果不存在：

```text
创建新的 Conversation
```

用户端不提供同时创建多个活动 Conversation 的能力。

---

## 8. 智能客服页面结构

页面分为：

```text
顶部状态区
消息历史区
操作区
```

### 8.1 顶部状态区

根据 Conversation 状态展示当前处理方：

- 智能客服；
- 等待人工客服；
- 人工客服已接入；
- 本次服务已结束。

具体映射见 `frontend-state-design.md`。

### 8.2 消息历史区

展示四种服务端 Message：

```text
USER
AGENT
HUMAN
SYSTEM
```

前端只负责展示，不自行创造服务端 Message。

### 8.3 操作区

根据 Conversation 状态决定：

- 是否允许文本输入；
- 是否显示发送按钮；
- 是否存在 Confirmation Card；
- 是否显示“开始新的咨询”。

---

## 9. Message 展示规则

### USER

显示为当前用户自己的消息。

### AGENT

明确标识为：

```text
智能客服
```

不得使用人工客服样式。

### HUMAN

明确标识为：

```text
人工客服
```

当前用户侧 Message API 不提供 HUMAN Message 的发送客服姓名，统一显示“人工客服”。

### SYSTEM

SYSTEM Message 用于流程状态提示，不作为普通聊天气泡处理。

典型内容包括：

```text
已提交质保申请并转人工处理
已进入人工处理
人工审核结果已记录
```

SYSTEM Message 应与 USER/AGENT/HUMAN 有明显视觉区别。

---

## 10. 用户发送消息

用户点击发送：

```text
POST /conversations/{conversation_id}/messages
```

请求期间：

- 不允许重复点击发送；
- 显示明确的处理状态；
- 不自动重复请求；
- 输入内容是否本地保留由具体前端实现决定，但服务端结果始终是最终事实来源。

成功响应包含：

```text
user_message
output_messages
conversation_status
confirmation
```

前端依据响应更新：

- 已发送 USER Message；
- AGENT/SYSTEM 输出；
- Conversation 状态；
- Confirmation Card。

---

## 11. Agent 普通回复

当：

```text
confirmation == null
conversation_status == AGENT_ACTIVE
```

前端直接展示 `output_messages`。

当前第一版采用完整 HTTP Response，不做 Token Streaming。

---

## 12. Confirmation Card

当响应存在：

```text
confirmation != null
```

前端在相关 Agent 回复附近显示独立的 Confirmation Card。

Card 至少展示：

- `summary`；
- 当前操作类型；
- 与用户判断有关的关键参数；
- “确认”；
- “取消”。

普通售后示例：

```text
确认售后申请

商品：Xiaomi Earbuds
类型：RETURN_REFUND
原因：左耳无声

[确认申请] [取消]
```

前端不得要求用户重新输入 Tool 参数。

---

## 13. Confirmation 操作

### 13.1 确认

调用 `POST /confirmations/{id}/confirm`。响应包含 `confirmation.conversation_id`、`output_messages` 与 `tool_result`，不包含 Conversation 状态。

成功后使用统一刷新流程：

- `GET /conversations/{conversation_id}`
- `GET /conversations/{conversation_id}/pending-confirmation`

其中 conversation_id 取自响应的 confirmation。展示响应中的 `output_messages`，并以重新读取的 Conversation 与 pending Confirmation 状态更新界面。质保确认如果触发 Handoff，以读取到的 `HANDOFF_PENDING` 显示等待人工状态。

### 13.2 取消

调用 `POST /confirmations/{id}/cancel`。成功响应是 ConfirmationRead，包含 `conversation_id`。随后按同一规则重新读取 Conversation 与待确认项：

- `GET /conversations/{conversation_id}`
- `GET /conversations/{conversation_id}/pending-confirmation`

使用服务端最新状态重新渲染；该 Confirmation 不再可重复使用。

### 13.3 聊天文本不构成确认

即使用户发送“确认”“可以”或“提交吧”，前端也不能直接调用 Confirmation confirm API。只有显式 UI 操作才构成授权。

## 14. Agent 普通售后流程

```text
USER
“帮我把昨天收到的耳机退掉”

↓
Agent 查询订单和资格
↓
必要时补问
↓
Agent 说明准备执行的操作
↓
Confirmation Card
↓
用户点击确认
↓
执行普通售后
↓
展示结果
```

在用户点击确认之前，不得出现“申请已创建”的 UI 状态。

---

## 15. 质保咨询与排障

典型流程：

```text
用户描述故障
↓
Agent 定位订单商品
↓
检查基础质保资格
↓
查询说明书 / Troubleshooting
↓
执行必要基础排查
```

如果问题解决：

```text
结束
不创建售后
```

如果问题仍存在且用户希望申请质保：

```text
Agent 创建质保 Confirmation
```

---

## 16. Warranty ALLOW

用户确认后，如果后端自动资格为 `ALLOW`：

```text
创建 WARRANTY_SERVICE / PENDING
+
创建 HandoffTicket
+
Conversation → HANDOFF_PENDING
```

用户端立即展示：

```text
正在等待人工客服接入
```

同时展示服务端 SYSTEM Message。

此后用户仍可继续发送 USER Message，但 Agent 不再回复。

---

## 17. Warranty MANUAL_REVIEW

如果基础质保资格需要人工核实：

```text
不创建 AfterSalesCase
→ 创建 HandoffTicket
→ Conversation → HANDOFF_PENDING
```

用户端可以显示：

```text
部分信息需要人工客服核实，正在为你转接人工。
```

不得显示：

```text
质保申请已提交成功
```

因为当前尚未创建正式质保申请。

---

## 18. 用户主动转人工

用户输入：

```text
转人工
找客服
我要人工客服
```

Agent 成功调用 Handoff 后：

```text
Conversation → HANDOFF_PENDING
```

用户端切换为等待人工状态。

Agent 不继续强迫用户补充原问题。

如果 Handoff 没有成功创建，界面不得显示“已转人工”。

---

## 19. HANDOFF_PENDING

该状态表示：

```text
人工工单已创建
客服尚未接单
```

页面明确显示：

```text
正在等待人工客服接入
```

用户仍可发送消息。

这些消息只保存到同一 Conversation，不触发 Agent。

用户端通过 polling 获取：

- Conversation 状态变化；
- 新 Message。

---

## 20. HUMAN_ACTIVE

客服接单后：

```text
Conversation → HUMAN_ACTIVE
```

用户端显示：

```text
人工客服已接入
```

当前用户侧 Conversation API 不暴露 Handoff assignee，因此只显示“人工客服已接入”，不显示具体客服姓名。

此时：

- 用户继续发送 USER Message；
- HUMAN Message 显示在同一聊天历史；
- Agent 不再运行。

---

## 21. CLOSED

Conversation 关闭后：

- 输入框禁用；
- 禁止继续发送消息；
- 显示“本次服务已结束”。

提供：

```text
开始新的咨询
```

点击后创建新的 Conversation。

如果当前流程产生了售后记录，可以提供：

```text
查看售后记录
```

入口。

---

## 22. 页面刷新恢复

刷新用户智能客服页时，从服务端恢复当前会话及相关状态。若浏览器路由/会话尚无 conversation_id，先调用 `GET /conversations`，选择唯一的非 `CLOSED` Conversation；随后读取：

- `GET /conversations/{conversation_id}`
- `GET /conversations/{conversation_id}/messages`
- `GET /conversations/{conversation_id}/pending-confirmation`

待确认查询返回 `{"confirmation": null}` 或 `{"confirmation": ConfirmationRead}`。存在 PENDING Confirmation 时恢复对应 Card；Conversation 已进入 Handoff 或 Closed 时按其服务端状态恢复页面。需要恢复售后列表时调用 `GET /after-sales`。不得仅依赖前端内存或本地缓存恢复业务状态。

## 23. 用户端错误处理

### 23.1 Agent Interaction Failure

用户消息可能已经成功持久化，因此前端不能简单删除刚才发送的消息。

收到 Agent 交互失败后：

```text
重新加载 Conversation Messages
```

然后显示安全提示：

```text
智能助手暂时无法完成回复，请稍后重试
```

不得自动重复提交原 USER Message。

### 23.2 Confirmation FAILED

显示：

```text
操作未完成
```

并展示后端允许暴露的业务说明。

不得自动重新执行 WRITE Tool。

### 23.3 Handoff 失败

前端重新读取 Conversation 状态。

只有服务端状态是 `HANDOFF_PENDING` 或 `HUMAN_ACTIVE` 时，才展示人工阶段 UI。

---

## 24. 用户端验收

至少验证：

1. 可以选择开发用户；
2. 可以查看自己的订单；
3. 可以进入订单详情；
4. 可以通过页面创建普通售后；
5. 可以查看售后记录；
6. 可以创建或继续当前 Conversation；
7. 可以正确展示 USER/AGENT/HUMAN/SYSTEM Message；
8. Agent 普通回复正常；
9. Confirmation 可以显式确认和取消；
10. 刷新后 PENDING Confirmation 可以恢复；
11. Handoff 后进入等待人工状态；
12. HANDOFF_PENDING 继续发送消息不会触发 Agent；
13. 客服接单后进入 HUMAN_ACTIVE；
14. 用户可以看到 HUMAN Message；
15. CLOSED 后不能继续发送；
16. 用户可以开始新的咨询；
17. `PROCESSING / REPAIR|REPLACEMENT` 不被展示为履约完成。
