# Afterflow 核心用户场景

本文描述当前阶段需要支持的主要真实用户流程，用于约束后续 Conversation、Agent、Tool 和 Handoff 设计。

当前已实现能力以代码和架构文档为准：Agent 可请求 Handoff；客服可接单、在同一 Conversation 对话、处理 MANUAL_REVIEW 资格与质保审核并关闭工单。生产客服认证和实际售后履约未实现。

---

## S1 用户自助查询

用户可以通过传统页面查询：

* 自己的订单；
* 商品信息；
* 已有售后记录；
* 售后状态；
* 规则、政策和商品知识。

简单查询不要求经过 Agent。

---

## S2 用户自助普通售后

用户在订单页面选择商品并申请：

```text
REFUND
EXCHANGE
RETURN_REFUND
```

流程：

```text
用户提交
→ AfterSalesService
→ 资格判断
→ 创建 AfterSalesCase 或拒绝
```

`WARRANTY_SERVICE` 不允许通过普通自助入口提交。

---

## S3 Agent 辅助普通售后

示例：

```text
用户：
“帮我把昨天收到的耳机退掉。”
```

流程：

```text
Agent 理解诉求
→ 查询订单
→ 定位商品
→ 信息不足时补问
→ 检查售后资格
→ 向用户确认具体操作
→ 创建普通售后
→ 返回结果
```

Agent 不自行选择存在歧义的订单或商品。

---

## S4 政策、规则和说明书咨询

示例：

```text
“超过七天还能退吗？”
“这个耳机怎么重置？”
“这个商品保修多久？”
```

流程：

```text
用户提问
→ Agent 定位相关商品
→ 查询业务事实和 Knowledge
→ 提取与当前问题有关的内容
→ 直接回答
```

Agent 应尽量提取用户真正需要的信息，而不是简单返回整篇文档。

无法可靠判断时转人工。

---

## S5 商品故障排查

示例：

```text
用户：
“我的耳机充不上电了。”
```

流程：

```text
定位商品
→ 查询说明书 / Troubleshooting
→ 指导安全的基础排查
→ 用户反馈结果
```

如果问题解决：

```text
结束，不创建售后
```

如果仍未解决：

```text
进入质保流程
```

Agent 不指导危险拆机、维修或其他超出知识安全边界的操作。

---

## S6 Agent 辅助质保

示例：

```text
“耳机左边没有声音，买了半年，可以保修吗？”
```

流程：

```text
定位订单商品
→ check_eligibility(WARRANTY_SERVICE)
```

### 基础资格 DENY

明确告知确定性原因。

如果用户存在争议，可转人工；不创建质保申请。

### 基础资格 MANUAL_REVIEW

说明基础事实需要人工核实：

```text
创建 HandoffTicket
不创建 AfterSalesCase
```

### 基础资格 ALLOW

继续：

```text
查询说明书 / Troubleshooting
→ 收集故障信息
→ 必要基础排查
```

如果问题解决，不创建售后。

如果问题仍存在且用户希望申请质保：

```text
用户明确确认
→ create_warranty_case()
→ 创建 WARRANTY_SERVICE / PENDING
→ warranty_resolution = null
→ 创建 HandoffTicket
→ 人工审核
```

维修还是换新由人工最终决定。

---

## S7 售后状态查询

示例：

```text
“我之前那个退货处理到哪了？”
```

Agent 查询当前用户售后记录。

如果存在多个可能记录，应让用户确认具体申请。

Agent 只描述系统已有状态，不承诺系统中不存在的处理时间或结果。

---

## S8 多轮补问

示例：

```text
用户：
“我的东西坏了。”
```

Agent 只补问完成当前任务必要的信息：

```text
是哪一件商品？
→ 什么故障现象？
→ 是否已经执行必要排查？
```

已经获得的信息保留在 Conversation 中，不重复询问。

---

## S9 用户主动转人工

示例：

```text
“转人工。”
“找客服。”
```

流程：

```text
Agent 调用 `request_handoff` 并持久化 HandoffTicket 与 SYSTEM 通知
→ Conversation 进入 `HANDOFF_PENDING`
→ 客服接单，进入 `HUMAN_ACTIVE`
→ USER/HUMAN 在同一 Conversation 对话
→ 客服关闭 Handoff 与 Conversation
```

用户明确要求人工后，不继续强迫用户使用 Agent。

---

## S10 系统主动转人工

以下情况可以主动转人工：

* Service 要求人工核实；
* 已正式创建质保申请；
* Knowledge 信息不足；
* Agent 无法可靠完成任务；
* 必要 Tool 持续失败；
* 可恢复范围之外的系统异常。

转人工时保存：

* 用户当前诉求；
* 相关订单和商品；
* 相关 AfterSalesCase；
* 已完成的重要查询；
* 已执行的故障排查；
* 转人工原因；
* 必要上下文摘要。

只有 HandoffTicket 真正创建成功后，系统才能告诉用户“已经转人工”。

当前实现限制：`request_handoff` Tool 只接受 `USER_REQUEST`、`KNOWLEDGE_INSUFFICIENT`、`AGENT_CANNOT_RESOLVE`；`MANUAL_REVIEW` 由确认后的质保工作流转交。工具持续失败或系统异常目前不会自动创建 Handoff。

---

## 核心闭环

Phase 3 已通过 SQLite 端到端与 PostgreSQL 16 专项验收。Handoff 关闭只记录本次审核/沟通结论，不会把质保单改成 `COMPLETED`，也不表示真实维修或换新已完成。

```text
用户消息
→ Conversation
→ Agent 理解
→ Tool / Knowledge
→ 必要多轮补问
→ 回复 / 创建售后
→ 必要时 Handoff
```

当前已实现最小客服身份记录、队列读取、接单、消息、人工资格核实、质保审核与关闭 API；生产认证、完整工作台、排队/SLA 和售后履约仍待后续实现。
