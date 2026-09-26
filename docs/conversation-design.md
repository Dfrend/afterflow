# Conversation Core 设计

本文定义 Afterflow 下一阶段 Conversation Core 的实现规格。

Conversation Core 已按本文实现；本文保留为 Core 设计依据。后续已实现 Agent Runtime、只读 Tool、需确认的普通售后与质保转人工 Action Tool、DeepSeek Provider 与 Conversation API 接入，完整人工客服系统仍未实现。

---

## 1. 实现范围

Conversation Core 只实现：

```text
Conversation
Message
HandoffTicket

ConversationService
HandoffService

基础 REST API
状态机
持久化
权限、事务和并发约束
测试
```

本阶段不实现：

```text
Agent Runtime
LLM
Tool Calling
SSE / WebSocket
AgentRun
Turn
ToolCall 持久化
AgentMemory
ApprovalRequest
客服账号体系
复杂工单系统
```

---

## 2. Conversation

Conversation 表示一次持续的客服会话。

字段：

| 字段           | 约束                      |
| ------------ | ----------------------- |
| `id`         | Integer PK              |
| `user_id`    | FK `users.id`，非空，有索引    |
| `status`     | `ConversationStatus`，非空 |
| `created_at` | timezone-aware DateTime |
| `updated_at` | timezone-aware DateTime |
| `closed_at`  | nullable DateTime       |

状态：

```text
AGENT_ACTIVE
HANDOFF_PENDING
HUMAN_ACTIVE
CLOSED
```

规则：

* 新建 Conversation 默认 `AGENT_ACTIVE`；
* 一个用户最多只能有一个非 `CLOSED` Conversation；
* `CLOSED` 后不能 reopen；
* 用户再次咨询时创建新的 Conversation；
* `updated_at` 表示最近会话活动时间，新增消息或状态变化时更新。

数据库应对“一个用户最多一个活跃 Conversation”提供最终约束，优先使用 PostgreSQL 部分唯一索引。

---

## 3. Message

Message 表示用户可见的真实会话记录。

字段：

| 字段                | 约束                      |
| ----------------- | ----------------------- |
| `id`              | Integer PK              |
| `conversation_id` | FK，非空，有索引               |
| `sender_type`     | `MessageSenderType`     |
| `content`         | Text，非空、trim 后不能为空      |
| `sequence_no`     | Integer，非空              |
| `created_at`      | timezone-aware DateTime |

发送者：

```text
USER
AGENT
HUMAN
SYSTEM
```

约束：

```text
UNIQUE(conversation_id, sequence_no)
```

`sequence_no` 从 1 开始。

新增消息时应在事务中锁定 Conversation，保证并发情况下消息顺序不会重复。

Message 创建后不支持修改或删除。

### 持久化内容

保存：

* 用户实际消息；
* Agent 最终展示给用户的回复；
* 人工客服回复；
* 必要的 SYSTEM 状态提示。

不保存到 Message：

* Prompt；
* Agent 内部上下文；
* ToolCall；
* Tool 参数和返回值；
* LLM 中间结果；
* 重试过程；
* 异常堆栈；
* token 统计。

Message 是会话历史，不是 Agent 执行日志。

---

## 4. 不同状态允许的 Message

| Conversation 状态   | USER | AGENT | HUMAN | SYSTEM |
| ----------------- | ---: | ----: | ----: | -----: |
| `AGENT_ACTIVE`    |    ✓ |     ✓ |     ✗ |      ✓ |
| `HANDOFF_PENDING` |    ✓ |     ✗ |     ✗ |      ✓ |
| `HUMAN_ACTIVE`    |    ✓ |     ✗ |     ✓ |      ✓ |
| `CLOSED`          |    ✗ |     ✗ |     ✗ |      ✗ |

ConversationService 必须校验这些规则。

---

## 5. HandoffTicket

HandoffTicket 表示当前 Conversation 需要人工继续处理。

字段：

| 字段                            | 约束                |
| ----------------------------- | ----------------- |
| `id`                          | Integer PK        |
| `conversation_id`             | FK，非空，UNIQUE      |
| `status`                      | `HandoffStatus`   |
| `reason`                      | `HandoffReason`   |
| `summary`                     | Text，非空           |
| `related_order_item_id`       | nullable FK       |
| `related_after_sales_case_id` | nullable FK       |
| `created_at`                  | DateTime          |
| `accepted_at`                 | nullable DateTime |
| `closed_at`                   | nullable DateTime |

一个 Conversation 第一阶段最多一个 HandoffTicket。

当前不记录具体 `assignee`。

HandoffReason：

```text
USER_REQUEST
MANUAL_REVIEW
AGENT_CANNOT_RESOLVE
KNOWLEDGE_INSUFFICIENT
TOOL_FAILURE
SYSTEM_ERROR
```

HandoffStatus：

```text
PENDING
PROCESSING
CLOSED
```

`summary` 必填，即使用户第一句话就是“转人工”。

---

## 6. 状态机

Conversation：

```text
AGENT_ACTIVE
   ├─ 问题结束 → CLOSED
   └─ 请求人工 → HANDOFF_PENDING
                      ↓
                  人工接受
                      ↓
                 HUMAN_ACTIVE
                      ↓
                  处理完成
                      ↓
                    CLOSED
```

HandoffTicket：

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

---

## 7. Handoff 操作规则

### request_handoff()

只允许：

```text
Conversation.AGENT_ACTIVE
→ HANDOFF_PENDING
```

同时创建：

```text
HandoffTicket.PENDING
```

两项修改必须在同一事务中完成。

重复 Handoff 必须拒绝。

### accept_handoff()

只允许：

```text
Conversation.HANDOFF_PENDING
+
HandoffTicket.PENDING
```

转换为：

```text
Conversation.HUMAN_ACTIVE
+
HandoffTicket.PROCESSING
```

同一事务完成。

### close_handoff()

只允许：

```text
Conversation.HUMAN_ACTIVE
+
HandoffTicket.PROCESSING
```

转换为：

```text
Conversation.CLOSED
+
HandoffTicket.CLOSED
```

并写入相应关闭时间。

只有 HandoffTicket 真正创建成功后，系统才能认为转人工成功。

---

## 8. ConversationService

第一阶段建议提供：

```text
create_conversation(user_id)
get_conversation(conversation_id, user_id)
get_active_conversation(user_id)
list_user_conversations(user_id)
list_messages(conversation_id, user_id)

add_user_message(conversation_id, user_id, content)
add_agent_message(conversation_id, content)
add_system_message(conversation_id, content)
add_human_message(conversation_id, content)

close_conversation(conversation_id, user_id)
```

职责：

* Conversation 所有权校验；
* 状态校验；
* Message sender/state 校验；
* Message 顺序；
* Conversation 生命周期；
* `updated_at` / `closed_at` 更新。

Agent、API 或其他调用方不得直接修改 Conversation ORM 状态。

---

## 9. HandoffService

建议提供：

```text
request_handoff(
    conversation_id,
    reason,
    summary,
    related_order_item_id=None,
    related_after_sales_case_id=None,
)

accept_handoff(ticket_id)

close_handoff(ticket_id)
```

职责：

* HandoffTicket 生命周期；
* Conversation 与 Ticket 状态同步；
* 防止重复 Handoff；
* 校验关联资源是否存在；
* 保证事务原子性。

---

## 10. REST API

Conversation Core 第一阶段只使用普通 REST，不实现流式返回。

建议：

```text
POST /conversations
GET  /conversations
GET  /conversations/{conversation_id}
GET  /conversations/{conversation_id}/messages

POST /conversations/{conversation_id}/messages
POST /conversations/{conversation_id}/close
```

其中：

```text
POST /conversations/{conversation_id}/messages
```

当前实现已扩展为：

```text
校验用户
→ 保存 USER Message
→ 提交事务并重新读取会话状态
→ AGENT_ACTIVE 时运行 AgentRuntime（只读查询或普通售后待确认提议）
→ 返回 user_message、output_messages、conversation_status、可空 confirmation
```

HANDOFF_PENDING、HUMAN_ACTIVE 仅保存 USER 消息；CLOSED 拒绝写入。Agent 失败不回滚已提交的 USER 消息。Conversation Core 初期的单 Message 响应已由交互结果响应取代。

Handoff 第一阶段以 Service 为主完成测试；如无当前实际前端需要，不必提前建设完整人工客服 HTTP API。

---

## 11. 权限

用户只能：

* 查询自己的 Conversation；
* 查询自己的 Message；
* 向自己的 Conversation 写 USER Message；
* 关闭自己的可关闭 Conversation。

`AGENT`、`SYSTEM`、`HUMAN` Message 由内部 Service 调用产生，不允许普通用户伪造 sender 类型。

---

## 12. 与现有业务的边界

Conversation Core 不复制现有业务规则。

未来：

```text
Conversation / Agent Runtime
→ Tool
→ OrderService / ProductService / AfterSalesService / KnowledgeService
```

权限、售后资格、质保期限、重复申请等仍由现有 Service 判断。

Conversation、AfterSalesCase、HandoffTicket 保持独立。

---

## 13. 验收条件

至少验证：

* 用户只能访问自己的 Conversation；
* 一个用户最多一个活跃 Conversation；
* CLOSED 后不能继续写消息；
* Message sequence 连续且并发下不重复；
* Message sender 与 Conversation 状态规则正确；
* request / accept / close Handoff 状态正确；
* Conversation 与 HandoffTicket 状态始终一致；
* Handoff 状态变化具有事务原子性；
* 一个 Conversation 不能创建多个 HandoffTicket；
* 不产生 Agent Runtime、ToolCall、LLM 等超出范围的实现。
