# Agent Context 设计

本文定义 Afterflow Agent Runtime 发送给 LLM 的上下文组成和边界。

Context 的目标是让模型获得完成当前任务所需的信息，同时避免将业务数据库、执行状态和无关信息全部塞入 Prompt。

当前已实现 System Prompt、全部用户可见会话历史、当前时间、Tool Definitions 和本轮临时 Tool History。Agent Loop 可为普通售后或质保转人工 WRITE Tool 创建 ConfirmationRequest，ContextBuilder 不注入待确认请求；长期记忆与 RAG 仍属于后续设计。

---

## 1. Context 组成

每次 LLM 调用的逻辑 Context 包括：

```text
System Prompt
Conversation History
Runtime Metadata
当前 Turn 的 Tool History
Available Tool Definitions
```

概念结构：

```text
AgentContext

messages: list[LLMMessage]
tools: list[ToolDefinition]
```

---

## 2. LLMMessage

LLMMessage 是 Runtime 内部结构，与数据库 `Message` 不同。

至少支持：

```text
SYSTEM
USER
ASSISTANT
TOOL
```

以及 Tool Calling 所需的必要字段，例如：

```text
tool_call_id
tool_name
content
arguments
```

LLMMessage 不持久化到数据库。

---

## 3. System Prompt

System Prompt 保存稳定的 Agent 行为规则，例如：

* Afterflow Agent 的职责；
* 何时查询业务 Tool；
* 不猜测订单、商品、售后等业务事实；
* 权限和业务规则必须交给 Service；
* 信息不足时补问；
* 无法可靠处理时 Handoff；
* 不承诺人工审核结果；
* 不执行危险维修指导；
* 有副作用操作必须经过 Runtime Confirmation。

当前 Prompt 还要求逐个调用 Tool、普通售后提交须等待独立确认、不得宣称未提供的质保提交等能力，并在排障文档未覆盖具体问题时说明知识边界。Prompt 不能替代 Runtime 的单 Tool Call 校验或 Service 的确定性规则；模型回答仍可能需要核对是否严格依据知识原文。

System Prompt 不重复硬编码：

```text
七天规则
质保期限计算
重复售后规则
具体数据库状态判断
```

这些由业务 Service 决定。

---

## 4. Conversation History

ContextBuilder 从当前 Conversation 读取持久化 Message。

映射：

```text
USER
→ LLM USER

AGENT
→ LLM ASSISTANT
```

`SYSTEM` Message 是用户可见系统通知，不具有 LLM System Prompt 的权限。

可以转换为普通历史内容，例如：

```text
ASSISTANT:
[系统通知] 已转接人工客服。
```

当前状态机下 Agent 不会在 `HUMAN_ACTIVE` 中继续运行，因此 HUMAN Message 第一阶段通常不会进入新的 Agent Turn。

---

## 5. Runtime Metadata

第一阶段只提供完成对话理解需要的少量可信运行时信息。

例如：

```text
current_time
```

用于理解：

```text
今天
昨天
上个月
刚才
```

以下信息主要属于 ToolContext，不应让模型作为权限依据：

```text
user_id
conversation_id
```

---

## 6. Tool Definitions

Context 中包含当前 Runtime 允许模型调用的 ToolDefinition。

每个 ToolDefinition 只暴露：

```text
name
description
input_schema
```

例如：

```text
get_order
check_after_sales_eligibility
get_related_knowledge
```

以下内部元数据不依赖 LLM：

```text
side_effect
requires_confirmation
terminal_on_success
execute()
```

它们由 Runtime 和 ToolRegistry 使用。

---

## 7. Tool History

当前 Agent Turn 内发生的 Tool Call 和 ToolResult 会加入本轮 Context。

例如：

```text
USER
“我的耳机可以保修吗？”

ASSISTANT
tool_call: list_user_orders

TOOL
orders = [...]

ASSISTANT
tool_call: check_after_sales_eligibility

TOOL
decision = ALLOW

ASSISTANT
最终回复
```

Tool History 只存在于当前 Turn。

DeepSeek thinking mode 使用 Tool 时，Provider 会将该 Turn 中 assistant Tool Call 的 `reasoning_content` 原样带回后续请求。它仅保存在内存 Context 中，不进入 Conversation Message 或数据库。模型一次返回多个 Tool Call 时，当前单调用 Runtime 明确拒绝。

第一阶段不写入：

```text
Message
ToolCall 表
AgentRun 表
```

下一 Turn 如仍需要这些业务事实，可以重新调用 Tool。

---

## 8. ContextBuilder

ContextBuilder 负责：

```text
读取 Conversation Message
↓
映射为 LLMMessage
↓
加入 System Prompt
↓
加入 Runtime Metadata
↓
加入可用 ToolDefinition
↓
生成 AgentContext
```

AgentRuntime 不自行拼接 Prompt 或数据库 Message。

---

## 9. ToolContext 与 AgentContext

两个概念必须区分。

### AgentContext

提供给 LLM：

```text
messages
tool definitions
```

用于推理和产生 Tool Call。

### ToolContext

只用于 Runtime 执行 Tool：

```text
user_id
conversation_id
```

ToolContext 不由 LLM生成。

例如：

```text
LLM:
get_order(order_id=10)

Runtime:
ToolContext(user_id=1)

Tool:
OrderService.get_user_order(10, 1)
```

---

## 10. Confirmation

Pending Confirmation 不通过普通聊天文本判断授权。

用户点击确认 / 取消按钮后走独立 Confirmation API。

因此正常 ContextBuilder 不需要将：

```text
PENDING ConfirmationRequest
```

转换成“等待 LLM 判断是否确认”的特殊上下文。

如果存在需要确认的操作，Agent Turn 已在创建 ConfirmationRequest 后结束。

---

## 11. Context 长度

第一阶段 Conversation 较短，直接加载当前 Conversation 全部用户可见 Message。

暂不实现：

```text
Conversation Summary
token window 自动裁剪
长期 Memory
语义历史检索
历史 Message 压缩
```

如果后续实际出现上下文长度问题，再增加独立的 Context Window 策略。

---

## 12. 业务事实获取原则

ContextBuilder 不主动预加载：

```text
全部用户订单
全部商品
全部售后记录
全部知识文档
```

需要业务事实时由 Agent 调用 Tool。

例如：

```text
“我昨天买的耳机坏了”

→ list_user_orders
→ 定位订单
→ get_order / get_product
```

这样可以减少无关 Context，并确保业务事实来自实时 Service。

---

## 13. Knowledge Context

政策、说明书、Troubleshooting 等内容不默认加入 System Prompt 或 Conversation Context。

Agent 根据需要调用：

```text
get_related_knowledge
```

未来：

```text
search_knowledge
```

Tool Result 再进入当前 Turn Context。

因此未来接入 RAG 不需要修改 ContextBuilder 的基本结构。

---

## 14. Context 持久化边界

持久化：

```text
Conversation
Message
ConfirmationRequest
```

不持久化：

```text
AgentContext
LLMMessage
System Prompt Snapshot
ToolDefinition Snapshot
Tool History
ToolResult
Runtime Metadata
```

后续只有在调试、评测或审计确有需求时，再增加执行日志能力。

---

## 15. 当前阶段不做

暂不设计：

```text
长期记忆
用户画像 Memory
Conversation Summary
Agent Scratchpad 持久化
向量化 Conversation 历史
复杂 Context Ranking
动态 Prompt 模板系统
多 Agent Context
```

第一阶段保持：

```text
稳定 System Prompt
+
真实 Conversation History
+
按需 Tool
```

即可。
