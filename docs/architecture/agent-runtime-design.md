# Agent Runtime 设计

本文定义 Afterflow Agent Runtime 的总体结构和执行边界。

Conversation Core 已实现。Agent Runtime 位于 Conversation 与业务 Tool 之间，负责驱动 LLM、执行 Agent Loop、处理确认、调用 Tool，并将最终用户可见结果写回 Conversation。

本文记录当前 Runtime 行为。Conversation API → ContextBuilder → LLMClient（Fake/DeepSeek）→ 单 Tool Call 顺序循环已实现；七个 READ_ONLY Tool 可直接执行，普通售后和质保 WRITE Tool 创建 ConfirmationRequest 并等待独立确认 API。唯一 CONTROL Tool `request_handoff` 经 HandoffWorkflowService 创建转人工和 SYSTEM 通知，成功后终止 Agent Turn。其他 WRITE/CONTROL Tool 尚未实现。Context 构建和具体 Tool Schema 见对应设计文档。

---

## 1. 设计目标

Agent Runtime 负责：

```text
接收一次用户消息
→ 构建 LLM 上下文
→ 调用 LLM
→ 处理 Tool Call
→ 必要时循环
→ 产生最终回复 / 确认请求 / Handoff
```

核心原则：

* Runtime 负责编排，不实现业务规则；
* Agent 只能通过 Tool 调用已有 Service；
* LLM 可以提出动作，但 Runtime 决定是否允许执行；
* 用户身份等可信信息由 Runtime 注入，不能由 LLM 提供；
* 有副作用的操作不能仅依赖 Prompt 控制；
* Agent 不直接访问 ORM、Repository 或 PostgreSQL。

---

## 2. 总体结构

```text
Conversation API
        ↓
ConversationInteractionService
        ↓
ConversationService
        ↓
保存 USER Message
        ↓
AgentRuntime
   ┌────┼───────────┐
   │    │           │
Context LLMClient ToolRegistry
Builder             │
   │                 ↓
   │              Tool
   │                 ↓
   │              Service
   │
   └──── Agent Loop ─┘
        ↓
ConversationService
        ↓
AGENT / SYSTEM Message
```

Runtime 不直接持久化 Conversation Message，而是调用 `ConversationService`。

---

## 3. 一次 Agent Turn

一次 Agent Turn 定义为：

> 一条新的 USER Message 触发 Agent 后，从开始处理到产生最终回复、创建 ConfirmationRequest 或进入 Handoff 为止。

第一阶段不建立数据库 `Turn` 实体。

入口概念：

```text
AgentRuntime.process_turn(
    conversation_id,
    user_message_id
)
```

开始执行前必须重新检查：

```text
Conversation.status == AGENT_ACTIVE
```

否则不运行 Agent。

---

## 4. Agent Loop

基本循环：

```text
构建 Context
    ↓
调用 LLM
    ↓
LLM Response
    │
    ├── Final Answer
    │       ↓
    │   保存 AGENT Message
    │       ↓
    │     Turn结束
    │
    └── Tool Call
            ↓
        ToolRegistry
            ↓
        校验 Tool 与参数
            ↓
     是否需要用户确认？
        │           │
       是           否
        │           │
        ↓           ↓
Confirmation    执行 Tool
Request             ↓
        │        ToolResult
        │           ↓
        │      加入当前 Turn Context
        │           ↓
        │        再次调用 LLM
        ↓
保存确认提示
        ↓
Turn结束
```

第一阶段规定：

* 单 Agent；
* Tool 顺序执行；
* 一次 LLM Step 最多处理一个 Tool Call；
* 不并行执行多个 Tool；
* Tool Result 只存在于当前 Turn Runtime Context；
* ToolCall / ToolResult 暂不持久化。

---

## 5. Context

每次 LLM 调用接收的逻辑 Context 包括：

```text
System Prompt
Conversation History
少量 Runtime Metadata
当前 Turn 的 Tool Call / Tool Result
Available Tool Definitions
```

其中：

```text
ToolDefinition
```

表示暴露给 LLM 的工具名称、描述和输入 Schema。

实际 Tool 执行时使用的：

```text
ToolContext
```

属于 Runtime 可信上下文，不由 LLM构造。

Context 的具体格式、消息映射、Tool Definition 构建方式等由单独文档定义。

---

## 6. LLM Client

Runtime 不直接绑定具体模型供应商。

提供统一 LLM Client 抽象，至少支持：

```text
messages
tools
→ response
```

LLM Response 第一阶段只需要表达：

```text
Final Answer
```

或：

```text
单个 Tool Call
```

LLM Client 负责具体供应商协议适配，AgentRuntime 不处理供应商专有格式。

当前实现提供 DeepSeek Chat Completions Provider（OpenAI Python SDK，`deepseek-flash`），通过现有配置加载模型、地址、推理等级和超时。非流式 Tool Calling 仍遵守单次一个 Tool Call 的 Runtime 约束；若模型返回多个 Tool Call，Provider 抛出 `InvalidLLMResponse`。

真实 Smoke 中即使传入 `parallel_tool_calls=false`，模型仍偶发返回多个 Tool Call。Runtime 将其视为无效响应并最多安全重试一次；连续发生时以失败结束，绝不执行其中任一调用。该行为属于当前 Provider 限制。

---

## 7. Tool 执行边界

Tool 通过 `ToolRegistry` 注册和查找。

每个 Tool 至少包含：

```text
name
description
input schema
side effect metadata
confirmation metadata
terminal metadata
execute()
```

Runtime 根据 Tool metadata 决定：

* 是否可以立即执行；
* 是否需要创建 ConfirmationRequest；
* Tool 成功后是否继续 Agent Loop；
* 是否立即终止当前 Turn。

Tool 的具体接口和第一批 Tool 列表由 `tool-system-design.md` 定义。

---

## 8. ToolContext

ToolContext 由 Runtime 创建，用于注入可信系统信息，例如：

```text
user_id
conversation_id
```

这些字段不能由 LLM Tool 参数覆盖。

例如模型只能提出：

```text
get_order(order_id=123)
```

实际执行时 Runtime 自动加入当前用户身份。

Tool 仍通过已有 Service 完成权限和业务规则校验。

---

## 9. Confirmation

需要用户授权的 Tool 不允许 Runtime 直接执行。

Runtime 创建持久化的：

```text
ConfirmationRequest
```

用于保存：

```text
conversation_id
tool_name
validated arguments
summary
status
```

状态第一阶段：

```text
PENDING
EXECUTED
CANCELLED
FAILED
```

一个 Conversation 同时最多存在一个 `PENDING` ConfirmationRequest。

ConfirmationRequest 保存的是**经过 Tool Schema 校验后的固定 Tool 参数**。

用户确认后不得重新让 LLM 生成 Tool 参数。

`create_self_service_case` 与 `submit_warranty_service` 均注册为需确认的 WRITE Tool。Runtime 只在 Tool Schema 校验与可信摘要生成后创建 `PENDING` 请求，不执行原 Tool。已有八个只读 Tool（含两个 Knowledge Tool）的执行路径不变。

---

## 10. Confirmation API

用户通过明确 UI 操作完成确认，不通过聊天文本授权。

建议：

```text
POST /confirmations/{id}/confirm
POST /confirmations/{id}/cancel
```

Confirm 请求不重新提交 Tool 参数。

流程：

```text
用户点击确认
→ 校验 ConfirmationRequest 属于当前用户
→ status == PENDING
→ Conversation == AGENT_ACTIVE
→ 读取已保存 tool_name + arguments
→ 执行 Tool
```

普通售后和质保 Tool 均已接通该流程。确认执行在外层事务中锁定会话和请求，读取冻结参数后调用 Tool；业务 Service 的内部提交只释放保存点。普通售后成功时原子提交售后记录、`EXECUTED` 和确定性 AGENT 结果消息；质保成功时原子提交质保单（`MANUAL_REVIEW` 除外）、HandoffTicket、Conversation 状态、`EXECUTED` 和 SYSTEM 消息。业务失败时 `FAILED` 且生成安全说明。WRITE Tool 不自动重试，取消仍为 `PENDING → CANCELLED`。

取消：

```text
PENDING → CANCELLED
```

用户在普通聊天中发送：

```text
“确认”
“可以”
“提交吧”
```

不直接构成副作用操作授权。

---

## 11. Tool 执行后的行为

普通 Tool：

```text
ToolResult
→ 加入当前 Turn Context
→ 再调用 LLM
→ 生成最终 AGENT Message
```

Terminal Tool 成功后立即结束 Agent Loop。

典型 terminal 行为包括：

```text
Handoff
质保提交并转人工
```

此类动作完成后不再要求 LLM继续决定下一业务步骤。

---

## 12. Conversation API 集成

现有：

```text
POST /conversations/{conversation_id}/messages
```

继续作为用户聊天入口。

增加应用编排层：

```text
ConversationInteractionService
```

流程：

```text
收到用户消息
↓
ConversationService.add_user_message()
↓
提交 USER Message
↓
重新检查 Conversation.status
```

### AGENT_ACTIVE

```text
AgentRuntime.process_turn()
```

### HANDOFF_PENDING

只保存 USER Message，不运行 Agent。

### HUMAN_ACTIVE

只保存 USER Message，不运行 Agent。

### CLOSED

沿用 Conversation Core 规则拒绝写入。

---

## 13. 事务边界

不得在一个长数据库事务中完成：

```text
保存 USER Message
→ 调用外部 LLM
→ 执行多个 Tool
→ 保存最终回复
```

推荐：

```text
事务 A
保存 USER Message
commit

↓

Agent Runtime / LLM / Tool

↓

事务 B
保存最终 AGENT / SYSTEM Message
commit
```

Tool 使用各自 Service 的事务边界。

即使 Agent 后续失败，用户已经发送的 Message 仍然保留。

---

## 14. 并发与状态检查

Agent Turn 开始前重新读取 Conversation 状态。

执行副作用 Tool 前再次检查必要状态。

写入 AGENT Message 时仍通过 `ConversationService` 完成 sender/state 校验。

因此即使 Agent 运行过程中 Conversation 已进入 Handoff：

```text
Agent 也不能继续向该 Conversation 写入 AGENT Message。
```

---

## 15. 异常处理

### LLM 输出或格式错误

允许有限重试。

第一阶段最多重试一次。

### Tool 参数错误

转换为结构化 Tool Error，可允许 LLM修正调用。

### 业务异常

例如：

```text
ResourceNotFound
PermissionDenied
BusinessRuleViolation
DuplicateRequest
```

属于正常业务结果，不自动重试。

转换成结构化 Tool Result 提供给 LLM解释。

### READ_ONLY Tool 技术异常

允许有限安全重试。

第一阶段最多一次。

### WRITE / CONTROL Tool

不自动重试。

避免出现业务实际成功但客户端误判失败后再次执行的情况。

### Runtime 无法继续

Runtime 不会根据错误自行推断业务原因或自动转人工。当前仅在模型给出合法 `request_handoff` 且工作流成功持久化 Ticket 与 SYSTEM 通知时才结束于 Handoff；否则安全失败并由 API 返回错误。

---

## 16. Loop Guard

第一阶段设置：

```text
max_steps
```

默认建议：

```text
8
```

并记录当前 Turn 的：

```text
tool_name + normalized arguments
```

连续重复相同 Tool 和相同参数达到限制时，停止重复调用。

Runtime 可以给模型一次调整策略机会；仍无法处理则进入 Handoff 或安全失败。

具体阈值使用配置，不硬编码在 Prompt 中。

---

## 17. Handoff

Agent 可以通过已注册的 `request_handoff` CONTROL Tool 请求 Handoff；参数只有受限原因与摘要，`user_id` 和 `conversation_id` 来自可信 ToolContext。允许的模型原因是 `USER_REQUEST`、`KNOWLEDGE_INSUFFICIENT`、`AGENT_CANNOT_RESOLVE`。`MANUAL_REVIEW` 由已确认的质保工作流产生，不能由该 Tool 冒充。HandoffWorkflowService 会取消旧的 PENDING Confirmation、创建 Ticket、写 SYSTEM 通知并一起提交。

Handoff 成功后：

```text
Conversation
AGENT_ACTIVE → HANDOFF_PENDING
```

Runtime 立即停止 Agent Loop。

用户可见提示使用 SYSTEM Message，不再调用 LLM生成后续业务回复。

当前 Runtime 不会自动将技术故障转为 Handoff；`TOOL_FAILURE` 和 `SYSTEM_ERROR` 虽保留在 HandoffReason 枚举中，但不属于 `request_handoff` Tool 的模型可选原因，也不会自动触发转人工。

---

## 18. Runtime 持久化边界

第一阶段持久化：

```text
Conversation
Message
HandoffTicket
ConfirmationRequest
```

暂不持久化：

```text
Turn
AgentRun
ToolCall
ToolResult
LLM Request
LLM Response
Prompt Snapshot
Token Usage
Runtime Context
```

后续如果出现审计、调试、评测或恢复需求，再单独引入执行日志模型。

---

## 19. API Response

Agent Runtime 接入后，Message POST 可以返回一次交互结果：

```text
user_message
output_messages
confirmation
conversation_status
```

普通回复：

```text
confirmation = null
```

需要用户确认时：

```text
confirmation = PENDING ConfirmationRequest
```

普通售后与质保提议返回 AGENT 确认提示及 `confirmation`；确认 API 返回最终 Confirmation、ToolResult 和确定性结果消息。普通售后结果为 AGENT Message，质保转人工结果为 SYSTEM Message。确认后的结果消息由已完成的 ToolResult 确定性生成，不在数据库写入事务内再次调用 LLM。

Handoff 后通常返回 SYSTEM Message 和新的 Conversation 状态。

未来切换 SSE 时可复用相同业务语义，只改变传输方式。

---

## 20. 当前阶段不做

本阶段不设计或实现：

```text
Multi-Agent
Plan-and-Solve
Reflection Agent
Subagent
异步 Worker
消息队列
长期 Memory
Conversation Summary
ToolCall 持久化
AgentRun 持久化
复杂审批流
自动恢复未完成 Turn
SSE / WebSocket
RAG 平台
```

RAG 后续通过 Knowledge Retrieval Tool 接入，不改变 Agent Runtime 主循环。

---

## 21. 后续设计文档

Runtime 具体依赖另行定义：

```text
docs/architecture/context-design.md
```

负责：

* LLMMessage；
* Conversation → LLM Context 映射；
* System Prompt；
* Tool Definition 注入；
* Runtime metadata；
* Context 长度管理。

以及：

```text
docs/architecture/tool-system-design.md
```

负责：

* Tool interface；
* ToolContext；
* ToolResult；
* ToolRegistry；
* Tool metadata；
* 第一批 Tool；
* 输入输出 Schema；
* Action Tool；
* Knowledge / RAG Tool 演进。

这些文档完成后再进入 Agent Runtime 实现阶段。


## T50.6 Knowledge Scope 生命周期

ToolContext每Turn仅以固定PLATFORM初始化。开始get_product/get_order/list_user_orders或带显式ID的get_related_knowledge前清除旧商品身份（包括参数非法、业务拒绝与技术重试）；只有成功的Business Product/Order结果可建立完整Scope组。多组商品/购买店铺歧义只保留平台，要求进一步查证；新商品缺少的字段不继承旧值。Knowledge Evidence不反向扩展Scope。Provider Retry复用当前不可变上下文，Tool重试结束前不发布中间身份；跨Turn/Conversation不复用Scope。

search_knowledge默认CONTEXT模式无商品身份时明确失败，PLATFORM模式显式限定平台，STORE模式仅使用已验证订单店铺；Core另行拒绝空filters。该Guard不修改Evidence归因、Confirmation/Handoff状态机或业务权限判断。
