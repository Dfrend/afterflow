# Conversation 与人工接管设计

本文描述 Afterflow 下一阶段的会话域设计。

本文属于**待实现设计**。当前仓库尚未实现 Conversation、Message、HandoffTicket、Agent Runtime 或人工客服流程。

---

## 1. 核心实体

第一阶段只引入：

```text
Conversation
Message
HandoffTicket
```

不提前增加 ToolCall、AgentRun、Turn、AgentMemory、ApprovalRequest 等模型。

---

## 2. Conversation

Conversation 表示一次持续的客服会话。

建议字段：

| 字段           | 说明      |
| ------------ | ------- |
| `id`         | 会话 ID   |
| `user_id`    | 所属用户    |
| `status`     | 当前状态    |
| `created_at` | 创建时间    |
| `updated_at` | 更新时间    |
| `closed_at`  | 关闭时间，可空 |

Conversation 不保存：

```text
current_order_id
current_product_id
intent
agent_memory
tool_results
```

这些属于 Agent Runtime 上下文。

---

## 3. Message

Message 表示 Conversation 中实际发生的用户可见消息。

建议字段：

| 字段                | 说明    |
| ----------------- | ----- |
| `id`              | 消息 ID |
| `conversation_id` | 所属会话  |
| `sender_type`     | 发送者   |
| `content`         | 消息正文  |
| `sequence_no`     | 会话内顺序 |
| `created_at`      | 创建时间  |

发送者类型：

```text
USER
AGENT
HUMAN
SYSTEM
```

建议约束：

```text
UNIQUE(conversation_id, sequence_no)
```

Tool 调用、LLM 内部执行过程和异常日志不属于 Message。

---

## 4. HandoffTicket

HandoffTicket 表示当前问题需要人工继续处理。

建议字段：

| 字段                            | 说明              |
| ----------------------------- | --------------- |
| `id`                          | Ticket ID       |
| `conversation_id`             | 来源 Conversation |
| `status`                      | 人工处理状态          |
| `reason`                      | 转人工原因           |
| `summary`                     | 当前问题摘要          |
| `related_order_item_id`       | 相关订单商品，可空       |
| `related_after_sales_case_id` | 相关售后，可空         |
| `created_at`                  | 创建时间            |
| `accepted_at`                 | 人工接入时间，可空       |
| `closed_at`                   | 关闭时间，可空         |

第一阶段一个 Conversation 最多存在一个 HandoffTicket。

暂不区分具体人工客服 `assignee`，默认只有一个逻辑人工处理入口。

---

## 5. HandoffReason

第一阶段支持：

```text
USER_REQUEST
MANUAL_REVIEW
AGENT_CANNOT_RESOLVE
KNOWLEDGE_INSUFFICIENT
TOOL_FAILURE
SYSTEM_ERROR
```

其中 `summary` 用于让人工快速了解：

* 用户诉求；
* 订单和商品；
* 已完成的查询；
* 已执行的故障排查；
* Service 重要结果；
* 当前尚未解决的问题。

summary 不替代完整 Message 历史。

---

## 6. Conversation 状态机

只保留四个状态：

```text
AGENT_ACTIVE
HANDOFF_PENDING
HUMAN_ACTIVE
CLOSED
```

状态流：

```text
                  ┌──────────────┐
                  │ AGENT_ACTIVE │
                  └──────┬───────┘
                         │
              ┌──────────┴──────────┐
              │                     │
           问题结束              需要人工
              │                     │
              ▼                     ▼
          ┌────────┐        ┌─────────────────┐
          │ CLOSED │        │ HANDOFF_PENDING │
          └────────┘        └────────┬────────┘
                                     │
                                  人工接入
                                     ▼
                             ┌──────────────┐
                             │ HUMAN_ACTIVE │
                             └──────┬───────┘
                                    │
                                 处理完成
                                    ▼
                                ┌────────┐
                                │ CLOSED │
                                └────────┘
```

不增加 `WAITING_USER`。等待用户回复属于普通会话行为。

---

## 7. 状态下的消息路由

### AGENT_ACTIVE

```text
USER Message
→ Agent Runtime
```

Agent 可以查询业务、Knowledge、补问和执行允许的 Tool。

### HANDOFF_PENDING

用户消息继续保存，但：

```text
不再触发 Agent 自动业务处理
```

### HUMAN_ACTIVE

```text
USER Message
→ 人工客服
```

人工回复保存为：

```text
sender_type = HUMAN
```

Agent 不自动回复。

### CLOSED

不继续向原 Conversation 写入新的普通客服消息。

用户再次咨询时创建新的 Conversation。

---

## 8. HandoffTicket 状态

第一阶段：

```text
PENDING
→ PROCESSING
→ CLOSED
```

对应关系：

```text
HandoffTicket.PENDING
↔ Conversation.HANDOFF_PENDING

HandoffTicket.PROCESSING
↔ Conversation.HUMAN_ACTIVE

HandoffTicket.CLOSED
↔ Conversation.CLOSED
```

第一阶段 Handoff 完成时同时关闭 Conversation。

---

## 9. 原子性要求

以下操作中 Conversation 和 HandoffTicket 状态必须在同一事务中修改：

```text
request_handoff()
accept_handoff()
close_handoff()
```

例如：

```text
创建 HandoffTicket(PENDING)
+
Conversation → HANDOFF_PENDING
```

必须同时成功或同时失败。

不能出现：

```text
Conversation = HANDOFF_PENDING
但没有 HandoffTicket
```

只有 HandoffTicket 成功持久化后，系统才能告诉用户已经完成转人工。

如果数据库等 Handoff 基础设施本身不可用，只能告知系统异常，不能伪造成功转接。

---

## 10. 与 AfterSalesCase 的关系

三个对象保持独立：

```text
Conversation
= 聊了什么

AfterSalesCase
= 形成了什么售后业务

HandoffTicket
= 什么问题需要人工处理
```

例如质保：

```text
基础质保数据无法确定
→ HandoffTicket
→ 没有 AfterSalesCase
```

而：

```text
WARRANTY_SERVICE 已正式创建
→ AfterSalesCase
→ HandoffTicket
→ 人工判断 REPAIR / REPLACEMENT
```

---

## 11. Service 边界

后续建议形成：

### ConversationService

负责：

```text
create_conversation()
get_conversation()
add_user_message()
add_agent_message()
add_human_message()
close_conversation()
```

以及会话归属、状态校验和消息顺序。

### HandoffService

负责：

```text
request_handoff()
accept_handoff()
close_handoff()
```

以及 Ticket 与 Conversation 状态同步。

Agent 不直接修改 Conversation 或 Handoff 数据库状态。

---

## 12. 与 Agent Runtime 的边界

Conversation 层负责：

```text
会话生命周期
消息持久化
当前处理方
人工接管
消息路由
```

Agent Runtime 负责：

```text
理解用户意图
构建上下文
Tool Calling
多轮补问
错误恢复
Loop Guard
生成回复
决定是否请求 Handoff
```

未来 Agent 仍通过 Tool 调用现有：

```text
OrderService
ProductService
AfterSalesService
KnowledgeService
```

不直接访问 Repository 或数据库。

---

## 13. 当前阶段不设计

暂不增加：

```text
Turn
AgentRun
ToolCall 持久化
AgentMemory
ContextSnapshot
ApprovalRequest
客服账号体系
客服分组与队列
SLA / Priority
多次 Handoff
Agent 辅助人工
```

只有核心场景实际需要时再扩展。

---

## 14. 实现完成后的文档同步

Conversation / Message / HandoffTicket 实现并测试通过后，再更新当前权威文档：

```text
data-model.md
architecture.md
data-flow.md
SERVICE_CONTRACTS.md
AGENTS.md
```

实现前不要把这些能力描述为当前已有功能。
